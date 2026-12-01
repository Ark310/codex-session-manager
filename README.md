# Codex Session Manager

> A zero-dependency Tkinter dashboard for everything OpenAI Codex is doing on your Windows machine: live processes, rollout sessions, token usage and rate-limit windows, with start / stop / kill controls.

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white)
![Tkinter](https://img.shields.io/badge/GUI-Tkinter-informational)
![Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen)
![Platform](https://img.shields.io/badge/platform-Windows-0078d6?logo=windows)
![License](https://img.shields.io/badge/license-MIT-green)
![Built with Codex](https://img.shields.io/badge/Built%20with-Codex-412991?logo=openai)

<!-- showcase:banner:start -->
> 🧭 Part of **Abdul Raqeeb Khatri's portfolio**: [📂 Hub](https://github.com/Ark310/portfolio) · [🌐 Site](https://portfolio.khatris.ca) · [💼 Experience](https://github.com/Ark310/experience)
<!-- showcase:banner:end -->

## Overview

When you run several Codex CLI sessions at once, it's hard to tell which terminals are still alive, which `node.exe` belongs to which session, and how much of your token budget and rate-limit window is left. Codex already writes all of this to local rollout files under `~/.codex/sessions`. This app reads those files and shows them on one screen, with controls to start a new session in any folder or end a runaway one.

It only reads session rollout files. It never opens `~/.codex/auth.json` or any other credential store.

<!-- showcase:why-impact:start -->
## 💡 Why I Built It

With several Codex CLI sessions open it was hard to tell which terminals were alive, which process belonged to which session, and how much of the token budget was left.

## 📈 Impact

- One screen shows every live session, its token usage and the rate-limit windows, with start, stop and kill controls.
- Reads only session rollout files and never touches credential stores.
- Built in one afternoon from a two-prompt brief.

`0 dependencies` · `22 rollouts parsed in live test`
<!-- showcase:why-impact:end -->

## Features

- **Process view**: lists `codex.exe`, the Node.js launcher and `codex-command-runner` tool processes via PowerShell CIM, with a `tasklist` fallback and a `ps` path for Linux/macOS. Node processes are tied to Codex by path, or by a start time within 30 s of a Codex process.
- **Session view**: every rollout JSONL with status (active / recent / closed), last activity, model, working directory, first prompt, total and last-turn tokens.
- **KPI cards**: active processes, tracked sessions, total tokens (in/out split), last-turn tokens, context-window fill %, and the latest rate-limit sample.
- **Usage tab**: aggregate input / cached / output / reasoning tokens, plus primary and secondary rate-limit windows with used % and reset time.
- **Session details**: select a session to see its token breakdown, tool-call count and message count.
- **Process control**: *Start Codex* opens a new terminal (Windows Terminal if present) in a chosen folder; *Stop Selected* / *Kill Selected* run `taskkill /T` (graceful or `/F`) on the selected process tree after you confirm.
- **CLI snapshot**: `--once` prints the same data as JSON for scripting.
- **Auto-refresh** every 5 s. Honours `CODEX_HOME`.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| GUI | Tkinter + ttk (stdlib) |
| Process discovery | PowerShell `Get-Process` → JSON, `tasklist /FO CSV` fallback, `ps` on POSIX |
| Data source | Codex rollout JSONL (`turn_context`, `event_msg/token_count`, `response_item`) |
| Launcher | Batch file that finds a working Python 3 interpreter |

## Architecture

```
 ~/.codex/sessions/**/*.jsonl ──► read_session() ──► SessionInfo ─┐
                                                                  ├─► KPI cards / Sessions / Usage tabs
 PowerShell CIM / tasklist / ps ─► get_codex_processes() ─► ProcessInfo ─┘        │
                                                                   Start / Stop / Kill (taskkill /T)
```

It's a single file (`codex_session_manager.py`, about 1,000 lines) with no third-party packages.

## Getting Started

```powershell
git clone https://github.com/Ark310/codex-session-manager.git
cd codex-session-manager
.\launch_codex_manager.bat          # or: python codex_session_manager.py
```

The launcher tries `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`, then `py -3`, then `python`, so it still works when an old terminal has a stale Store alias.

Text snapshot instead of the GUI:

```powershell
python .\codex_session_manager.py --once
```

> Stopping or killing the process that owns your *current* Codex conversation ends that conversation. Check the PID before you confirm.

## Configuration

| Setting | Default | How to change |
|---------|---------|---------------|
| Codex home | `%USERPROFILE%\.codex` | set `CODEX_HOME` |
| Refresh interval | 5 s | `REFRESH_MS` in the script |
| "Active" window | 30 min | `ACTIVE_SESSION_MINUTES` in the script |

## Project Journey

- **2026-05-04**: built in one afternoon from a single request: *"a codex session manager … a python gui which shows my sessions active on codex … kill start stop … track token usage in a KPI style dashboard"*. The dashboard came first, then a follow-up prompt to *"install the needed python and settings"* produced the interpreter-hunting launcher and the run notes.
- History was reconstructed from file modification times (the folder was never under git). The three source commits match the order the files were written.

## 🤖 Built with AI

- Written by **OpenAI Codex** (CLI) in **1 session, 2 prompts**, about 1.5 hours on 2026-05-04, then reviewed and packaged for this portfolio with **Claude Code**.
- **3** source commits plus the portfolio-layer commits. Every commit carries a `Co-Authored-By: Claude` trailer under this portfolio's conventions.
- Verification: `py_compile` and a live `--once` snapshot run against a real `~/.codex` (22 rollout files parsed). There's no automated test suite yet.

## License

MIT, see [LICENSE](LICENSE).

<!-- showcase:footer:start -->
---

<p align="center"><a href="https://github.com/Ark310/portfolio">← Back to the portfolio hub</a> · <a href="https://portfolio.khatris.ca">Interactive site</a> · <a href="https://github.com/Ark310/experience">Experience</a></p>

**Related projects:** [Knowledge Base Assistant](https://github.com/Ark310/knowledge-base-assistant) · [BLNS: Sanctions Screening R&D](https://github.com/Ark310/blns-sanctions-screening-rag) · [Local LLM Setup](https://github.com/Ark310/local-llm-setup)
<!-- showcase:footer:end -->

## Author

**Abdul Raqeeb Khatri** ([@Ark310](https://github.com/Ark310))
