# CHERRY

CHERRY is a Windows-first cursor-side AI companion. It understands the active application, explains unfamiliar interfaces, points to relevant controls, and performs approved actions through Model Context Protocol (MCP) servers.

The product has four interaction modes:

- **Auto** chooses the least-powerful mode required by each request while preserving approvals.

- **Explain** reads context and answers without changing application state.
- **Guide** moves your existing Windows pointer and adds a nearby guidance label without clicking.
- **Act** dispatches allowed MCP or desktop actions through CHERRY's approval policy.

## MVP flow

CHERRY now runs the full local host loop:

- Windows active-application detection
- Active-window screenshot context for vision-capable models, including a foreground fallback for GPU-rendered apps
- Clicky-inspired cursor palette summoned with `Ctrl+Alt+Space`
- Auto, Explain, Guide, and policy-gated Act modes
- Native Windows pointing, clicking, typing, and shortcut tools
- Cloud-model onboarding with API keys stored in Windows Credential Manager
- Active model selection synchronized across Companion and Models, and saved between launches
- Local Ollama onboarding without an API key
- OpenAI Responses, Anthropic Messages, and Ollama Chat tool-call loops
- Push-to-talk recording and OpenAI transcription
- Local stdio and remote Streamable HTTP MCP servers
- Secure bearer-token storage for remote MCP servers
- Live connector/model testing, tool discovery, tool calls, and result verification
- Per-server application matching and enable/disable controls
- Explicit approval for untrusted writes and destructive/external actions

## Development setup

Requirements:

- Windows 10 or 11
- Python 3.11+

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m cherry
```

On first run, open **Models**, connect OpenAI/Anthropic or local Ollama, and test
the connection. Add optional app-specific servers in **MCP Hub**. Return to
**Companion**, choose a mode, and run a request—or press `Ctrl+Alt+Space` from
another application.

Run tests:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Build the Windows application:

```powershell
.\scripts\build.ps1
```

The executable directory is written to `dist\CHERRY`. GitHub Actions also
publishes a `CHERRY-windows` artifact for every push to `main`.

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

CHERRY prefers structured app MCP tools and falls back to its controlled native
Windows tools. Credentials are never stored in registry JSON; provider and
connector secrets belong in Windows Credential Manager. The active-window
screenshot is sent only when **Include window screenshot** is checked.

## Repository layout

```text
src/cherry/
  app.py                 Qt application and tray lifecycle
  core/                  modes, policy, and shared models
  desktop/               Windows state and cursor overlay
  integrations/          MCP configuration and registry
  providers/             model adapters and secure onboarding
  ui/                    companion window and MCP Hub
tests/                    unit, protocol, and end-to-end loop tests
```

## Safety defaults

- Read-only tools may run in all modes.
- Write tools require Act mode.
- External communication and destructive actions require an explicit approval record.
- Arbitrary code execution starts disabled.
- Custom local MCP servers are unverified and run with the user's operating-system permissions.

## MVP boundaries

- Push-to-talk transcription currently requires an OpenAI provider; typed
  requests work with every provider.
- OAuth browser handshakes are not yet automatic. Remote MCP bearer tokens are
  supported and stored securely.
- Desktop coordinate actions depend on the current screenshot and window staying
  in the same position during the run.

