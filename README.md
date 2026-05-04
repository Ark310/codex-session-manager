# Codex Session Manager

Local Python/Tkinter GUI for watching Codex sessions on this Windows machine.

## What It Shows

- Running Codex-related processes, including `codex.exe`, launcher `node.exe`, and `codex-command-runner`.
- Session files from `%USERPROFILE%\.codex\sessions`.
- KPI cards for active processes, tracked sessions, total tokens, last turn tokens, context window usage, and rate limit samples.
- Per-session token totals from `token_count` events in Codex rollout JSONL files.

The app reads session rollout files only. It does not read `%USERPROFILE%\.codex\auth.json`.

## Controls

- `Start Codex` opens a new Codex terminal in the selected folder.
- `Stop Selected` runs `taskkill /PID <pid> /T` for the selected process tree.
- `Kill Selected` runs `taskkill /PID <pid> /T /F`.
- `Open Session Files` opens the local session folder in Explorer.

Stopping or killing the process that owns your current Codex conversation will end that conversation, so check the selected PID before confirming.

## Run

Double-click:

```bat
launch_codex_manager.bat
```

Or run directly:

```powershell
cd codex-session-manager
.\launch_codex_manager.bat
```

Python 3.12 is installed at:

```text
%LOCALAPPDATA%\Programs\Python\Python312\python.exe
```

The launcher uses that interpreter directly, so it works even if the Windows `py` launcher or Microsoft Store Python alias is stale in an old terminal session.

## CLI Snapshot

For a text snapshot instead of the GUI:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" .\codex_session_manager.py --once
```
