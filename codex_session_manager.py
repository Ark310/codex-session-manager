from __future__ import annotations

import json
import os
import csv
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = "Codex Session Manager"
REFRESH_MS = 5000
ACTIVE_SESSION_MINUTES = 30


def codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".codex"


CODEX_HOME = codex_home()
SESSION_ROOT = CODEX_HOME / "sessions"


TOKEN_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)


@dataclass
class ProcessInfo:
    pid: int
    name: str
    kind: str
    started: datetime | None = None
    path: str = ""
    command_line: str = ""


@dataclass
class SessionInfo:
    session_id: str
    path: Path
    status: str
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    model: str = ""
    cwd: str = ""
    first_prompt: str = ""
    line_count: int = 0
    tool_calls: int = 0
    user_messages: int = 0
    total_usage: dict[str, int] = field(default_factory=dict)
    last_usage: dict[str, int] = field(default_factory=dict)
    context_window: int | None = None
    rate_limits: dict[str, Any] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return int(self.total_usage.get("total_tokens") or 0)

    @property
    def last_tokens(self) -> int:
        return int(self.last_usage.get("total_tokens") or 0)


def parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone()
    text = str(value).strip()
    match = re.fullmatch(r"/Date\((\d+)(?:[+-]\d+)?\)/", text)
    if match:
        return datetime.fromtimestamp(int(match.group(1)) / 1000, tz=timezone.utc).astimezone()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).astimezone()
    except ValueError:
        return None


def parse_epoch(value: Any) -> datetime | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(seconds, tz=timezone.utc).astimezone()


def format_time(value: datetime | None) -> str:
    if not value:
        return "N/A"
    return value.strftime("%Y-%m-%d %H:%M:%S")


def format_age(value: datetime | None) -> str:
    if not value:
        return "N/A"
    seconds = max(0, int((datetime.now().astimezone() - value).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h {minutes % 60}m"
    return f"{hours // 24}d {hours % 24}h"


def compact_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    sign = "-" if number < 0 else ""
    number = abs(number)
    if number >= 1_000_000_000:
        return f"{sign}{number / 1_000_000_000:.1f}B"
    if number >= 1_000_000:
        return f"{sign}{number / 1_000_000:.1f}M"
    if number >= 1_000:
        return f"{sign}{number / 1_000:.1f}K"
    return f"{sign}{int(number):,}"


def as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def extract_session_id(path: Path) -> str:
    match = re.search(
        r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
        path.name,
    )
    if match:
        return match.group(1)
    return path.stem


def process_kind(name: str, path: str, command_line: str) -> str:
    haystack = f"{name} {path} {command_line}".lower()
    if "codex-command-runner" in haystack:
        return "Tool runner"
    if name.lower() in {"codex", "codex.exe"} or "\\vendor\\" in haystack:
        return "Codex session"
    if "codex.js" in haystack or "@openai\\codex" in haystack or "@openai/codex" in haystack:
        return "Codex launcher"
    return "Codex related"


def powershell_json(script: str, timeout: int = 6) -> Any:
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or completed.stdout or "PowerShell command failed").strip())
    output = completed.stdout.strip()
    if not output:
        return []
    return json.loads(output)


def get_codex_processes() -> list[ProcessInfo]:
    if os.name != "nt":
        return get_codex_processes_posix()

    script = r"""
$items = Get-Process | Where-Object {
  $_.Id -ne $PID -and ($_.ProcessName -match '(?i)codex|node')
} | ForEach-Object {
  $path = ''
  $startTime = $null
  try { $path = $_.Path } catch { $path = '' }
  try { $startTime = $_.StartTime } catch { $startTime = $null }
  [PSCustomObject]@{
    ProcessId = $_.Id
    Name = $_.ProcessName
    CommandLine = ''
    CreationDate = $startTime
    ExecutablePath = $path
  }
}
if ($null -eq $items) { @() | ConvertTo-Json -Compress }
else { @($items) | ConvertTo-Json -Compress -Depth 3 }
"""
    try:
        raw_items = powershell_json(script)
    except Exception:
        return get_codex_processes_tasklist()

    if isinstance(raw_items, dict):
        raw_items = [raw_items]

    processes: list[ProcessInfo] = []
    current_pid = os.getpid()
    for item in raw_items:
        pid = as_int(item.get("ProcessId"))
        if pid == current_pid:
            continue
        name = str(item.get("Name") or "")
        path = str(item.get("ExecutablePath") or "")
        command_line = str(item.get("CommandLine") or "")
        kind = process_kind(name, path, command_line)
        processes.append(
            ProcessInfo(
                pid=pid,
                name=name,
                kind=kind,
                started=parse_datetime(item.get("CreationDate")),
                path=path,
                command_line=command_line,
            )
        )
    processes = filter_probable_codex_processes(processes)
    return sorted(processes, key=lambda item: (item.kind, item.pid))


def filter_probable_codex_processes(processes: list[ProcessInfo]) -> list[ProcessInfo]:
    codex_starts = [
        process.started
        for process in processes
        if "codex" in process.name.lower() and process.started is not None
    ]
    filtered: list[ProcessInfo] = []
    for process in processes:
        if process.name.lower() not in {"node", "node.exe"}:
            filtered.append(process)
            continue
        haystack = f"{process.path} {process.command_line}".lower()
        if "codex" in haystack:
            process.kind = "Codex launcher"
            filtered.append(process)
            continue
        if process.started and any(abs((process.started - start).total_seconds()) <= 30 for start in codex_starts):
            process.kind = "Codex launcher"
            process.path = process.path or "Node.js process started near a Codex process."
            filtered.append(process)
    return filtered


def get_codex_processes_tasklist() -> list[ProcessInfo]:
    completed = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        timeout=6,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        return []

    processes: list[ProcessInfo] = []
    for row in csv.reader(completed.stdout.splitlines()):
        if len(row) < 2:
            continue
        name = row[0]
        if "codex" not in name.lower():
            continue
        pid = as_int(row[1])
        processes.append(
            ProcessInfo(
                pid=pid,
                name=name,
                kind=process_kind(name, "", ""),
                path="Process path unavailable; using tasklist fallback.",
            )
        )
    return sorted(processes, key=lambda item: item.pid)


def get_codex_processes_posix() -> list[ProcessInfo]:
    completed = subprocess.run(
        ["ps", "-eo", "pid=,comm=,lstart=,args="],
        capture_output=True,
        text=True,
        timeout=6,
    )
    processes: list[ProcessInfo] = []
    if completed.returncode != 0:
        return processes
    current_pid = os.getpid()
    for line in completed.stdout.splitlines():
        if "codex" not in line.lower():
            continue
        parts = line.split(None, 7)
        if len(parts) < 8:
            continue
        pid = as_int(parts[0])
        if pid == current_pid:
            continue
        name = parts[1]
        date_text = " ".join(parts[2:7])
        command_line = parts[7]
        try:
            started = datetime.strptime(date_text, "%a %b %d %H:%M:%S %Y").replace(tzinfo=datetime.now().astimezone().tzinfo)
        except ValueError:
            started = None
        processes.append(
            ProcessInfo(
                pid=pid,
                name=name,
                kind=process_kind(name, "", command_line),
                started=started,
                command_line=command_line,
            )
        )
    return sorted(processes, key=lambda item: item.pid)


def classify_session(last_seen: datetime | None, active_processes: int) -> str:
    if not last_seen:
        return "empty"
    minutes = (datetime.now().astimezone() - last_seen).total_seconds() / 60
    if active_processes and minutes <= ACTIVE_SESSION_MINUTES:
        return "active"
    if minutes <= 120:
        return "recent"
    return "closed"


def read_session(path: Path, active_processes: int) -> SessionInfo:
    first_seen: datetime | None = None
    last_seen: datetime | None = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    model = ""
    cwd = ""
    first_prompt = ""
    line_count = 0
    tool_calls = 0
    user_messages = 0
    total_usage: dict[str, int] = {}
    last_usage: dict[str, int] = {}
    context_window: int | None = None
    rate_limits: dict[str, Any] = {}

    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                line_count += 1
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue

                timestamp = parse_datetime(event.get("timestamp"))
                if timestamp:
                    if first_seen is None:
                        first_seen = timestamp
                    last_seen = timestamp

                payload = event.get("payload") or {}
                event_type = event.get("type")

                if event_type == "turn_context":
                    model = str(payload.get("model") or model)
                    cwd = str(payload.get("cwd") or cwd)
                    continue

                if event_type == "response_item":
                    response_type = payload.get("type")
                    if response_type == "function_call":
                        tool_calls += 1
                    if response_type == "message" and payload.get("role") == "user":
                        user_messages += 1
                        if not first_prompt:
                            first_prompt = message_text(payload.get("content"))
                    continue

                if event_type != "event_msg":
                    continue

                payload_type = payload.get("type")
                if payload_type == "user_message":
                    user_messages += 1
                    if not first_prompt:
                        first_prompt = str(payload.get("message") or "")
                    continue

                if payload_type != "token_count":
                    continue

                info = payload.get("info") or {}
                raw_total = info.get("total_token_usage") or {}
                raw_last = info.get("last_token_usage") or {}
                total_usage = {key: as_int(raw_total.get(key)) for key in TOKEN_FIELDS}
                last_usage = {key: as_int(raw_last.get(key)) for key in TOKEN_FIELDS}
                context_window = as_int(info.get("model_context_window")) or None
                rate_limits = payload.get("rate_limits") or {}
    except OSError:
        pass

    return SessionInfo(
        session_id=extract_session_id(path),
        path=path,
        status="empty" if line_count == 0 else classify_session(last_seen, active_processes),
        first_seen=first_seen,
        last_seen=last_seen,
        model=model,
        cwd=cwd,
        first_prompt=first_prompt,
        line_count=line_count,
        tool_calls=tool_calls,
        user_messages=user_messages,
        total_usage=total_usage,
        last_usage=last_usage,
        context_window=context_window,
        rate_limits=rate_limits,
    )


def message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, dict) and item.get("text"):
            parts.append(str(item["text"]))
    return "\n".join(parts)


def get_sessions(active_processes: int) -> list[SessionInfo]:
    if not SESSION_ROOT.exists():
        return []
    sessions = [read_session(path, active_processes) for path in SESSION_ROOT.rglob("*.jsonl")]
    return sorted(sessions, key=lambda item: item.last_seen or datetime.min.replace(tzinfo=timezone.utc), reverse=True)


def aggregate_usage(sessions: list[SessionInfo]) -> dict[str, int]:
    totals = {key: 0 for key in TOKEN_FIELDS}
    for session in sessions:
        for key in TOKEN_FIELDS:
            totals[key] += as_int(session.total_usage.get(key))
    return totals


def latest_session(sessions: list[SessionInfo]) -> SessionInfo | None:
    if not sessions:
        return None
    return max(sessions, key=lambda item: item.last_seen or datetime.min.replace(tzinfo=timezone.utc))


def find_codex_command(processes: list[ProcessInfo] | None = None) -> str:
    candidates = [
        shutil.which("codex.cmd"),
        shutil.which("codex.exe"),
        shutil.which("codex"),
    ]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(str(Path(appdata) / "npm" / "codex.cmd"))
    if processes:
        for process in processes:
            if process.kind == "Codex session" and process.path:
                candidates.append(process.path)
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(Path(candidate))
    return "codex"


def stop_process(pid: int, force: bool) -> tuple[bool, str]:
    if os.name == "nt":
        command = ["taskkill", "/PID", str(pid), "/T"]
        if force:
            command.append("/F")
    else:
        command = ["kill", "-9" if force else "-TERM", str(pid)]
    completed = subprocess.run(command, capture_output=True, text=True)
    output = (completed.stdout or completed.stderr or "").strip()
    return completed.returncode == 0, output


class KpiCard(ttk.Frame):
    def __init__(self, master: tk.Widget, title: str) -> None:
        super().__init__(master, style="Card.TFrame", padding=(14, 10))
        self.columnconfigure(0, weight=1)
        self.title_label = ttk.Label(self, text=title, style="CardTitle.TLabel")
        self.value_label = ttk.Label(self, text="0", style="CardValue.TLabel")
        self.detail_label = ttk.Label(self, text="", style="CardDetail.TLabel")
        self.title_label.grid(row=0, column=0, sticky="w")
        self.value_label.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.detail_label.grid(row=2, column=0, sticky="w", pady=(4, 0))

    def set(self, value: str, detail: str = "") -> None:
        self.value_label.configure(text=value)
        self.detail_label.configure(text=detail)


class CodexSessionManager(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.processes: list[ProcessInfo] = []
        self.sessions: list[SessionInfo] = []
        self.session_by_iid: dict[str, SessionInfo] = {}
        self.process_by_iid: dict[str, ProcessInfo] = {}
        self.after_id: str | None = None
        self.auto_refresh = tk.BooleanVar(value=True)
        self.workdir = tk.StringVar(value=str(Path.home()))

        self.configure_style()
        self.build_ui()
        self.refresh()

    def configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        base_bg = "#f3f6f8"
        panel_bg = "#ffffff"
        border = "#d6dde3"
        text = "#1f2933"
        muted = "#5f6b7a"
        accent = "#1f7a8c"

        self.configure(bg=base_bg)
        style.configure(".", font=("Segoe UI", 9), background=base_bg, foreground=text)
        style.configure("TFrame", background=base_bg)
        style.configure("Card.TFrame", background=panel_bg, relief="solid", borderwidth=1)
        style.configure("CardTitle.TLabel", background=panel_bg, foreground=muted, font=("Segoe UI", 9))
        style.configure("CardValue.TLabel", background=panel_bg, foreground=text, font=("Segoe UI Semibold", 20))
        style.configure("CardDetail.TLabel", background=panel_bg, foreground=muted, font=("Segoe UI", 8))
        style.configure("Header.TLabel", background=base_bg, foreground=text, font=("Segoe UI Semibold", 16))
        style.configure("Muted.TLabel", background=base_bg, foreground=muted)
        style.configure("Accent.TButton", foreground=accent)
        style.configure("Treeview", rowheight=25, fieldbackground=panel_bg, background=panel_bg)
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9))

    def build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        header = ttk.Frame(self, padding=(14, 12, 14, 4))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)

        ttk.Label(header, text=APP_TITLE, style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text=f"Data source: {SESSION_ROOT}",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))

        toolbar = ttk.Frame(header)
        toolbar.grid(row=0, column=1, rowspan=2, sticky="e")
        ttk.Button(toolbar, text="Refresh", command=self.refresh).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(toolbar, text="Start Codex", command=self.start_codex, style="Accent.TButton").grid(row=0, column=1, padx=(0, 6))
        ttk.Button(toolbar, text="Stop Selected", command=lambda: self.stop_selected(False)).grid(row=0, column=2, padx=(0, 6))
        ttk.Button(toolbar, text="Kill Selected", command=lambda: self.stop_selected(True)).grid(row=0, column=3, padx=(0, 6))
        ttk.Checkbutton(toolbar, text="Auto refresh", variable=self.auto_refresh, command=self.reschedule).grid(row=0, column=4)

        workdir_bar = ttk.Frame(self, padding=(14, 0, 14, 6))
        workdir_bar.grid(row=1, column=0, sticky="ew")
        workdir_bar.columnconfigure(1, weight=1)
        ttk.Label(workdir_bar, text="New session folder").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(workdir_bar, textvariable=self.workdir).grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(workdir_bar, text="Browse", command=self.choose_workdir).grid(row=0, column=2, padx=(0, 6))
        ttk.Button(workdir_bar, text="Open Session Files", command=self.open_session_folder).grid(row=0, column=3)

        body = ttk.Frame(self, padding=(14, 0, 14, 10))
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)

        cards = ttk.Frame(body)
        cards.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        for index in range(6):
            cards.columnconfigure(index, weight=1, uniform="cards")

        self.kpis: dict[str, KpiCard] = {
            "active": KpiCard(cards, "Active Processes"),
            "sessions": KpiCard(cards, "Tracked Sessions"),
            "tokens": KpiCard(cards, "Total Tokens"),
            "last": KpiCard(cards, "Last Turn"),
            "context": KpiCard(cards, "Context Use"),
            "limit": KpiCard(cards, "Rate Limit"),
        }
        for index, card in enumerate(self.kpis.values()):
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 6, 0))

        notebook = ttk.Notebook(body)
        notebook.grid(row=1, column=0, sticky="nsew")
        notebook.add(self.build_process_tab(notebook), text="Processes")
        notebook.add(self.build_session_tab(notebook), text="Sessions")
        notebook.add(self.build_usage_tab(notebook), text="Usage")

        self.status = ttk.Label(self, text="", anchor="w", padding=(14, 6), style="Muted.TLabel")
        self.status.grid(row=3, column=0, sticky="ew")

    def build_process_tab(self, master: tk.Widget) -> ttk.Frame:
        frame = ttk.Frame(master, padding=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        columns = ("pid", "kind", "name", "started", "uptime", "path")
        self.process_tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        for column, heading, width in (
            ("pid", "PID", 80),
            ("kind", "Kind", 130),
            ("name", "Process", 170),
            ("started", "Started", 155),
            ("uptime", "Uptime", 95),
            ("path", "Path / command", 520),
        ):
            self.process_tree.heading(column, text=heading)
            self.process_tree.column(column, width=width, anchor="w", stretch=column == "path")

        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.process_tree.yview)
        self.process_tree.configure(yscrollcommand=scroll.set)
        self.process_tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        return frame

    def build_session_tab(self, master: tk.Widget) -> ttk.Frame:
        frame = ttk.Frame(master, padding=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=3)
        frame.rowconfigure(1, weight=1)

        columns = ("status", "last", "model", "total", "last_tokens", "cwd", "prompt")
        self.session_tree = ttk.Treeview(frame, columns=columns, show="tree headings", selectmode="browse")
        self.session_tree.heading("#0", text="Session")
        self.session_tree.column("#0", width=255, anchor="w", stretch=False)
        for column, heading, width in (
            ("status", "Status", 75),
            ("last", "Last seen", 150),
            ("model", "Model", 95),
            ("total", "Total tokens", 100),
            ("last_tokens", "Last turn", 90),
            ("cwd", "Working folder", 270),
            ("prompt", "First prompt", 360),
        ):
            self.session_tree.heading(column, text=heading)
            self.session_tree.column(column, width=width, anchor="w", stretch=column in {"cwd", "prompt"})

        self.session_tree.bind("<<TreeviewSelect>>", self.show_session_details)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.session_tree.yview)
        self.session_tree.configure(yscrollcommand=scroll.set)
        self.session_tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        self.detail_text = tk.Text(frame, height=8, wrap="word", borderwidth=1, relief="solid")
        self.detail_text.configure(font=("Consolas", 9), background="#ffffff", foreground="#1f2933")
        self.detail_text.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
        return frame

    def build_usage_tab(self, master: tk.Widget) -> ttk.Frame:
        frame = ttk.Frame(master, padding=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        columns = ("metric", "value", "detail")
        self.usage_tree = ttk.Treeview(frame, columns=columns, show="headings")
        for column, heading, width in (
            ("metric", "Metric", 220),
            ("value", "Value", 160),
            ("detail", "Detail", 700),
        ):
            self.usage_tree.heading(column, text=heading)
            self.usage_tree.column(column, width=width, anchor="w", stretch=column == "detail")
        self.usage_tree.grid(row=0, column=0, sticky="nsew")
        return frame

    def choose_workdir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.workdir.get() or str(Path.home()))
        if selected:
            self.workdir.set(selected)

    def open_session_folder(self) -> None:
        if not SESSION_ROOT.exists():
            messagebox.showinfo(APP_TITLE, f"Session folder does not exist yet:\n{SESSION_ROOT}")
            return
        if os.name == "nt":
            os.startfile(str(SESSION_ROOT))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(SESSION_ROOT)])

    def start_codex(self) -> None:
        folder = Path(self.workdir.get()).expanduser()
        if not folder.exists() or not folder.is_dir():
            messagebox.showerror(APP_TITLE, f"Folder does not exist:\n{folder}")
            return

        command = find_codex_command(self.processes)
        try:
            if os.name == "nt":
                terminal = shutil.which("wt.exe")
                if terminal:
                    subprocess.Popen([terminal, "-d", str(folder), command])
                else:
                    subprocess.Popen(
                        f'start "Codex" /D "{folder}" "{command}"',
                        shell=True,
                    )
            else:
                subprocess.Popen([command], cwd=str(folder))
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Could not start Codex:\n{exc}")
            return

        self.status.configure(text=f"Started Codex in {folder}")
        self.after(1200, self.refresh)

    def selected_process(self) -> ProcessInfo | None:
        selection = self.process_tree.selection()
        if not selection:
            return None
        return self.process_by_iid.get(selection[0])

    def stop_selected(self, force: bool) -> None:
        process = self.selected_process()
        if not process:
            messagebox.showinfo(APP_TITLE, "Select a process first.")
            return

        action = "kill" if force else "stop"
        prompt = (
            f"{action.capitalize()} PID {process.pid} ({process.name})?\n\n"
            "This controls the selected local Codex process tree."
        )
        if not messagebox.askyesno(APP_TITLE, prompt):
            return

        ok, output = stop_process(process.pid, force)
        if ok:
            self.status.configure(text=f"{action.capitalize()} requested for PID {process.pid}. {output}")
            self.after(1200, self.refresh)
        else:
            messagebox.showerror(APP_TITLE, f"Could not {action} PID {process.pid}:\n{output}")

    def refresh(self) -> None:
        started = time.time()
        try:
            self.processes = get_codex_processes()
            active_count = sum(1 for process in self.processes if process.kind != "Tool runner")
            self.sessions = get_sessions(active_count)
            self.update_kpis()
            self.update_process_tree()
            self.update_session_tree()
            self.update_usage_tree()
            elapsed = time.time() - started
            self.status.configure(
                text=(
                    f"Updated {datetime.now().strftime('%H:%M:%S')} in {elapsed:.1f}s. "
                    f"Codex home: {CODEX_HOME}"
                )
            )
        except Exception as exc:  # Keep the GUI alive even if Codex changes a local format.
            self.status.configure(text=f"Refresh failed: {exc}")
        self.reschedule()

    def reschedule(self) -> None:
        if self.after_id:
            try:
                self.after_cancel(self.after_id)
            except tk.TclError:
                pass
            self.after_id = None
        if self.auto_refresh.get():
            self.after_id = self.after(REFRESH_MS, self.refresh)

    def update_kpis(self) -> None:
        totals = aggregate_usage(self.sessions)
        latest = latest_session(self.sessions)
        process_sessions = sum(1 for process in self.processes if process.kind == "Codex session")
        runners = sum(1 for process in self.processes if process.kind == "Tool runner")
        recent_sessions = sum(1 for session in self.sessions if session.status in {"active", "recent"})

        self.kpis["active"].set(
            str(process_sessions),
            f"{runners} tool runner(s), {len(self.processes)} related process(es)",
        )
        self.kpis["sessions"].set(
            str(len(self.sessions)),
            f"{recent_sessions} active/recent session file(s)",
        )
        self.kpis["tokens"].set(
            compact_number(totals["total_tokens"]),
            f"{compact_number(totals['input_tokens'])} in, {compact_number(totals['output_tokens'])} out",
        )

        if latest:
            self.kpis["last"].set(
                compact_number(latest.last_tokens),
                f"{format_age(latest.last_seen)} ago in {latest.model or 'unknown model'}",
            )
            context_detail = "No context window reported"
            context_value = "N/A"
            if latest.context_window and latest.last_tokens:
                percent = min(999.0, (latest.last_tokens / latest.context_window) * 100)
                context_value = f"{percent:.1f}%"
                context_detail = f"{compact_number(latest.last_tokens)} of {compact_number(latest.context_window)}"
            self.kpis["context"].set(context_value, context_detail)

            primary = (latest.rate_limits or {}).get("primary") or {}
            used = primary.get("used_percent")
            reset = parse_epoch(primary.get("resets_at"))
            if used is None:
                self.kpis["limit"].set("N/A", "No rate limit sample yet")
            else:
                self.kpis["limit"].set(f"{float(used):.1f}%", f"Resets {format_time(reset)}")
        else:
            self.kpis["last"].set("0", "No token samples")
            self.kpis["context"].set("N/A", "No session files")
            self.kpis["limit"].set("N/A", "No rate limit sample")

    def update_process_tree(self) -> None:
        selected_pid = None
        selected = self.selected_process()
        if selected:
            selected_pid = selected.pid

        self.process_tree.delete(*self.process_tree.get_children())
        self.process_by_iid.clear()

        for process in self.processes:
            path = process.path or process.command_line
            iid = f"pid-{process.pid}"
            self.process_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    process.pid,
                    process.kind,
                    process.name,
                    format_time(process.started),
                    format_age(process.started),
                    path,
                ),
            )
            self.process_by_iid[iid] = process
            if selected_pid == process.pid:
                self.process_tree.selection_set(iid)

    def update_session_tree(self) -> None:
        selected_id = None
        selection = self.session_tree.selection()
        if selection:
            session = self.session_by_iid.get(selection[0])
            if session:
                selected_id = session.session_id

        self.session_tree.delete(*self.session_tree.get_children())
        self.session_by_iid.clear()

        for index, session in enumerate(self.sessions):
            iid = f"session-{index}"
            self.session_tree.insert(
                "",
                "end",
                iid=iid,
                text=session.session_id,
                values=(
                    session.status,
                    format_time(session.last_seen),
                    session.model or "N/A",
                    compact_number(session.total_tokens),
                    compact_number(session.last_tokens),
                    session.cwd or "N/A",
                    one_line(session.first_prompt),
                ),
            )
            self.session_by_iid[iid] = session
            if selected_id == session.session_id:
                self.session_tree.selection_set(iid)

        if not self.session_tree.selection() and self.sessions:
            first = self.session_tree.get_children()[0]
            self.session_tree.selection_set(first)
        self.show_session_details()

    def update_usage_tree(self) -> None:
        self.usage_tree.delete(*self.usage_tree.get_children())
        totals = aggregate_usage(self.sessions)
        latest = latest_session(self.sessions)
        rows: list[tuple[str, str, str]] = [
            ("Total tokens", f"{totals['total_tokens']:,}", "Sum of latest total_token_usage from each rollout file."),
            ("Input tokens", f"{totals['input_tokens']:,}", "Includes cached and uncached input tokens as reported by Codex."),
            ("Cached input tokens", f"{totals['cached_input_tokens']:,}", "Cached prompt tokens reported by the latest token_count event per session."),
            ("Output tokens", f"{totals['output_tokens']:,}", "Assistant output tokens reported by Codex."),
            ("Reasoning output tokens", f"{totals['reasoning_output_tokens']:,}", "Reasoning tokens when the model reports them."),
            ("Session files", f"{len(self.sessions):,}", str(SESSION_ROOT)),
            ("Process samples", f"{len(self.processes):,}", "Running local processes whose name or command line looks Codex-related."),
        ]
        if latest:
            rows.extend(rate_limit_rows(latest))
        for row in rows:
            self.usage_tree.insert("", "end", values=row)

    def show_session_details(self, _event: tk.Event | None = None) -> None:
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        selection = self.session_tree.selection()
        if not selection:
            self.detail_text.insert("end", "Select a session to see details.")
            self.detail_text.configure(state="disabled")
            return

        session = self.session_by_iid.get(selection[0])
        if not session:
            self.detail_text.configure(state="disabled")
            return

        details = [
            f"Session: {session.session_id}",
            f"File: {session.path}",
            f"Status: {session.status}",
            f"Started: {format_time(session.first_seen)}",
            f"Last seen: {format_time(session.last_seen)} ({format_age(session.last_seen)} ago)",
            f"Model: {session.model or 'N/A'}",
            f"Working folder: {session.cwd or 'N/A'}",
            f"Messages: {session.user_messages} user message(s), {session.tool_calls} tool call(s), {session.line_count} JSONL event(s)",
            (
                "Tokens: "
                f"{session.total_tokens:,} total, "
                f"{as_int(session.total_usage.get('input_tokens')):,} input, "
                f"{as_int(session.total_usage.get('cached_input_tokens')):,} cached, "
                f"{as_int(session.total_usage.get('output_tokens')):,} output, "
                f"{as_int(session.total_usage.get('reasoning_output_tokens')):,} reasoning"
            ),
            "",
            "First prompt:",
            session.first_prompt or "N/A",
        ]
        self.detail_text.insert("end", "\n".join(details))
        self.detail_text.configure(state="disabled")


def one_line(value: str, limit: int = 140) -> str:
    text = " ".join((value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def rate_limit_rows(session: SessionInfo) -> list[tuple[str, str, str]]:
    rate_limits = session.rate_limits or {}
    rows: list[tuple[str, str, str]] = []
    plan_type = rate_limits.get("plan_type")
    if plan_type:
        rows.append(("Plan type", str(plan_type), "From the latest token_count rate_limits payload."))
    for name in ("primary", "secondary"):
        bucket = rate_limits.get(name) or {}
        if not bucket:
            continue
        reset = parse_epoch(bucket.get("resets_at"))
        used = bucket.get("used_percent")
        window = bucket.get("window_minutes")
        rows.append(
            (
                f"{name.capitalize()} limit",
                "N/A" if used is None else f"{float(used):.1f}%",
                f"Window {window or 'N/A'} minutes. Resets {format_time(reset)}.",
            )
        )
    reached = rate_limits.get("rate_limit_reached_type")
    if reached:
        rows.append(("Limit reached", str(reached), "Latest reported rate limit reached type."))
    return rows


def print_snapshot() -> int:
    processes = get_codex_processes()
    sessions = get_sessions(sum(1 for process in processes if process.kind != "Tool runner"))
    totals = aggregate_usage(sessions)
    latest = latest_session(sessions)
    snapshot = {
        "codex_home": str(CODEX_HOME),
        "active_processes": [process.__dict__ | {"started": format_time(process.started)} for process in processes],
        "session_count": len(sessions),
        "token_totals": totals,
        "latest_session": None
        if latest is None
        else {
            "session_id": latest.session_id,
            "status": latest.status,
            "last_seen": format_time(latest.last_seen),
            "model": latest.model,
            "total_tokens": latest.total_tokens,
            "last_tokens": latest.last_tokens,
            "path": str(latest.path),
        },
    }
    print(json.dumps(snapshot, indent=2))
    return 0


def main() -> int:
    if "--once" in sys.argv:
        return print_snapshot()
    app = CodexSessionManager()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
