# CHERRY

CHERRY is a Windows-first cursor-side AI companion. It understands the active application, explains unfamiliar interfaces, points to relevant controls, and performs approved actions through Model Context Protocol (MCP) servers.

The product has three interaction modes:

- **Explain** reads context and answers without changing application state.
- **Guide** adds a visual cursor overlay and instructions without clicking.
- **Act** dispatches allowed MCP or desktop actions through CHERRY's approval policy.

## Current milestone

This repository currently contains the desktop foundation:

- Windows active-application detection
- Clicky-inspired transparent cursor companion overlay
- Cursor-side prompt palette summoned with `Ctrl+Alt+Space`
- Explain, Guide, and Act mode state
- Cloud-model onboarding with API keys stored in Windows Credential Manager
- Local Ollama onboarding without an API key
- Persistent MCP server registry
- Add-local-server and add-remote-server flows
- Live MCP connection testing and tool discovery
- Per-server application matching and enable/disable controls
- Policy primitives for read, write, external, destructive, and arbitrary-code tools

The next milestone keeps MCP sessions alive for tool calls, adds provider onboarding, then adds push-to-talk voice.

## Development setup

Requirements:

- Windows 10 or 11
- Python 3.11+

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m cherry
```

Run tests:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Architecture

```text
Voice, text, and shortcuts
            |
      CHERRY desktop host
            |
  mode + policy + approvals
            |
       capability router
      /        |         \
 Desktop MCP  App MCPs  Browser/File MCPs
```

CHERRY prefers structured app MCP tools, falls back to Windows Accessibility, and uses screen vision primarily for explanation and guidance. Credentials are never stored in the MCP registry JSON; provider and connector secrets belong in Windows Credential Manager.

## Repository layout

```text
src/cherry/
  app.py                 Qt application and tray lifecycle
  core/                  modes, policy, and shared models
  desktop/               Windows state and cursor overlay
  integrations/          MCP configuration and registry
  ui/                    companion window and MCP Hub
tests/                    policy and registry tests
```

## Safety defaults

- Read-only tools may run in all modes.
- Write tools require Act mode.
- External communication and destructive actions require an explicit approval record.
- Arbitrary code execution starts disabled.
- Custom local MCP servers are unverified and run with the user's operating-system permissions.

