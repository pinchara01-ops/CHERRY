# CHERRY

CHERRY is a Windows-first cursor-side AI companion. It looks at the application you are
working in, explains unfamiliar interfaces, points at the control to use next, performs
approved actions, and calls Model Context Protocol (MCP) servers.

## One loop, one memory

Every request, whether typed, spoken, sent from the palette or triggered by clicking what
CHERRY pointed at, runs the same turn:

```text
observe    screenshot + window + Windows UI Automation controls
context    recent exchanges + task state (goal, last action, expected result)
model      one call: text, a pointer, screen actions or MCP tool calls
respond    show the text, move the pointer
act        consent -> ONE action -> observe again, in the same conversation
remember   save the exchange without coordinates, update the task
```

There are no separate modes. An answer is a turn with no action, guidance is a turn that
points, and doing it for you is a turn that loops. The task goal survives window switches,
pauses and follow-ups such as "next" or "continue". **New task** clears it.

The one setting is **CHERRY may act on screen: Ask first / Never**.

## Architecture

```mermaid
flowchart LR
    ask["You<br/>type, talk, click"] --> loop
    subgraph loop["CHERRY Turn Pipeline"]
        direction LR
        observe["Observe"] --> model["Model"] --> consent["Policy and<br/>consent"] --> act["One action"]
        act --> observe
    end
    consent --> tools
    subgraph tools["Tools (MCP contract)"]
        screen["Screen and windows"]
        files["Shared files"]
        mcp["External MCP servers"]
    end
    loop --> answer["Answer, pointer,<br/>drawings, voice"]
```

| Tool group | Tools | Asks you first |
|---|---|---|
| Screen | `desktop_list_windows`, `desktop_wait`, `desktop_activate_window`, `desktop_click`, `desktop_type_text`, `desktop_press_keys` | Actions: once per task; delete, send or pay: every time |
| Windows | `desktop_look_at_window` | Every time |
| Files | `files_find`, `files_list`, `files_read`, `files_outline`, `files_show` | Only folders you share |
| External | Any `stdio` or Streamable HTTP MCP server | By risk and trust |

Built-in tools use the MCP tool contract and run inside CHERRY; external servers are called
over the Model Context Protocol.

- **[High and low level design](docs/architecture.md)**: components, turn sequence, consent,
  protocols and data
- **[Tool catalogue](docs/mcp-tools.md)**: every tool's schema, annotations, risk and consent

## Observability

Press **Live dashboard** in CHERRY (or pick it in the companion menu). A browser on the same
computer opens `http://127.0.0.1:8765/` and updates every second:

| Shown | Meaning |
|---|---|
| Actions per minute | Everything CHERRY did: requests, tool calls, voice, skills and your clicks |
| Errors | Failures in the last hour, with a chart for the last five minutes |
| Latency | Median and 95th percentile, overall and for model requests; consent waiting excluded |
| Active users and devices | This computer plus devices watching an open study room |
| Live log | Time, kind, action, outcome and duration |

To see it move, open the dashboard and do any five things, for example press **New sticky
note** a few times. Only metadata is recorded (never requests, replies, screen text or keys),
in `%LOCALAPPDATA%\CHERRY\events.jsonl`. The dashboard is not reachable from the network.

## CI/CD pipeline

[`pipeline.yml`](.github/workflows/pipeline.yml) runs on every push and pull request:

```mermaid
flowchart LR
    push["git push"] --> test["Lint and test<br/>(Windows)"]
    test -- "main only" --> deploy["Stamp commit,<br/>deploy website"]
    deploy --> check["Confirm the commit<br/>is live"]
    test -- "main only" --> build["Build Windows app<br/>(artifact)"]
```

A failing test stops the deployment. To watch it: edit any line in `site/index.html`, commit
to `main`, open the **Actions** tab, then reload [contactmikasa.org](https://contactmikasa.org).
The footer and [`/version.json`](https://contactmikasa.org/version.json) show the deployed
commit.

Deployment needs one repository secret, `VERCEL_TOKEN`
(**Settings → Secrets and variables → Actions**).

## Commit and README tools

[`whackiest/`](whackiest) adds two reusable tools:

- **Commit hooks** that read staged changes and suggest a message such as
  `unbreak: resolve client issue`, for you to review and edit
- A **GitHub Action** that keeps a README section suited to each project's kind

```powershell
python -m whackiest install
```

See [docs/whackiest.md](docs/whackiest.md).

## Features

- Cursor palette summoned with `Ctrl+Alt+Space`
- **Voice:** add an ElevenLabs key in the **Voice** tab, hold both `Ctrl` keys (or another
  shortcut you choose), ask, and release. CHERRY answers aloud; Esc, Stop or talking again
  silences it. Say "stop" to cancel. Action approvals are still clicks
- A **companion** sits in the bottom corner above the taskbar. Click it for the features and
  permissions; give it your own pictures in the **Character** tab (transparent PNGs named
  `idle_01.png`, `speaking_01.png` and so on; states idle, listening, thinking, speaking,
  pointing, offering, happy, error)
- A playful or plain **personality**, and an optional offer of help when you seem stuck
  (judged only from quiet time; nothing is captured unless you accept)
- Web links in replies are clickable, and CHERRY opens one only when you say yes
- Or use the slim floating **pill**: drag it anywhere (it stays there), hover for talk,
  type, stop and open, and drop text files, selected text or a folder onto it. Dropped items
  go with your next question; a dropped folder asks before it is shared
- Written instructions appear in a scrollable, movable panel in the corner farthest from the
  control to click, with only a short tag at the control, so menus stay visible
- On-screen highlights, circles and arrows: ask CHERRY to highlight something or give a tour
- A **whiteboard** beside your page: ask "teach me unit 2" or "draw this as a flowchart".
  It draws flowcharts, mind maps, timelines, bar and line charts, and **Next** continues the
  lesson. It reads only what is visible, so scroll the document as you go
- **Show CHERRY in recordings** for demos; the model's screenshot still leaves CHERRY out
- **Move any box** out of the way by dragging it; the whiteboard, instruction panel, offers
  and Stop button stay where you put them, progress captions follow the Stop button, and the
  whiteboard folds to its title
- **Sticky notes and reminders:** add one from the app or companion menu, or ask "remind me
  in 25 minutes". Notes are movable, editable and survive restarts
- **Across windows:** ask CHERRY to compare this page with another open window. After your
  yes it looks at that window without switching to it
- **Skills:** repeat the same screen task three times and CHERRY offers to save it. "run
  <name>" then replays it without calling the model, asking for any text that changes
- **Study room:** share CHERRY's whiteboard and highlights with people on your network
  through a private link; they can tap the picture to point at a spot
- **Gravity shelf:** drag text, links, pictures and text files onto a shelf above the
  taskbar, or snip part of the screen onto it. **Sweep into a report** combines the cards into
  a short report and a whiteboard diagram
- **Live portals:** box part of a window and it floats in its own small view, updating while
  other windows cover it. Share it in a study room, or **Watch** a classmate's to float theirs
- **Ghost hands:** allow it for ten minutes and classmates see their named pointer and
  sketches on your screen over what you shared; ask CHERRY to explain what they marked
- **Flow shield:** after 90 seconds of steady work the screen edges frost and CHERRY holds its
  offers and classmate sketches until you pause
- The pointer glides to its target so viewers can follow it
- Pointing aimed with UI Automation control bounds, falling back to screenshot pixels for
  applications that draw their own interface
- A fresh screenshot after every action for OpenAI, Anthropic and Ollama
- Native Windows clicking, typing, shortcuts and window switching
- CHERRY's own windows are excluded from the screenshots it sends
- Cloud-model onboarding with API keys stored in Windows Credential Manager
- Push-to-talk recording and OpenAI transcription
- **Files:** share folders in the **Files** tab and CHERRY searches names and text in them
  and their subfolders without clicking, reads text and code files, outlines Python files
  and can open Explorer at a result. Read-only; hidden and secret-looking files, links out
  of a shared folder and cloud-only files are not read
- Local stdio and remote Streamable HTTP MCP servers, matched per application
- Secure bearer-token storage for remote MCP servers

## Memory

CHERRY keeps the current task, the last 10 exchanges, a journal of the last 40 tasks and up
to 30 notes in `%LOCALAPPDATA%\CHERRY\memory.json`, so you can close it and ask "what
were we doing yesterday?" later. Say "remember that ..." to save a note; CHERRY shows what
it saved. A note is accepted only when your own request asks for one, never from screen
text or tool results. **Memory** shows and deletes what is stored; **New task** ends the
current task but keeps notes and the journal. A task idle for six hours is not resumed
unless you say "continue" or similar.

The file is unencrypted and its contents are sent to your model provider with requests.
Consent to act on screen is never saved.

## Development setup

Requirements:

- Windows 10 (2004 or later) or Windows 11
- Python 3.11+

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m cherry
```

On first run, open **Models**, connect OpenAI/Anthropic or local Ollama, and test
the connection. Add optional app-specific servers in **MCP Hub**. Return to
**Companion** and run a request, or press `Ctrl+Alt+Space` from another application.

Run tests:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Build the Windows application:

```powershell
.\scripts\build.ps1
```

The executable directory is written to `dist\CHERRY`. The pipeline also publishes a
`CHERRY-windows` artifact for every push to `main`.

## Repository layout

```text
src/cherry/
  app.py          Qt application and tray lifecycle
  core/           observation, tool and policy models
  runtime/        Turn Pipeline, memory, screen tools, pointing
  desktop/        desktop environment (Windows and fake), capture, UIA, input, overlay
  integrations/   MCP configuration, registry, client
  files/          shared-folder search and reading
  sharing/        study room server and viewer page
  observability/  event log, metrics and live dashboard
  providers/      model adapters, voice and secure onboarding
  ui/             companion, palette, boxes, portals, MCP Hub
docs/             architecture and tool catalogue
scripts/          Windows build, tool catalogue export, site stamping
site/             landing page deployed by the pipeline
tests/            unit, protocol and loop tests
```

Extension points: `desktop/environment.py` (another desktop backend or richer actions),
`runtime/memory.py` `Memory` (searchable memory), `ModelSession` (model routing) and the
`TurnPipeline` constructor (background agents).

## Safety

- Reading the active window and read-only tools are always allowed. Looking at any other
  window needs your yes each time.
- A skill shows its steps before it runs, finds each control by name, stops if the app or
  control is not there, and still asks before deleting, sending or paying.
- Ghost hands is off until you allow it, ends by itself after ten minutes, and only draws:
  nothing a guest sends is ever clicked or typed.
- A portal shows one window only, and is shared only after your yes for that portal.
- The flow shield reads how long input has been quiet, whether the pointer moved and the
  front window. It never reads keys.
- Shelf cards stay on this computer until you sweep them to your model provider.
- A study room is off until you open it. It sends only answers that came with a drawing: the
  whiteboard, the explanation and the highlighted window. Anyone on the network with the link
  can watch; the connection is not encrypted. Close the room or quit CHERRY to end access.
- Screen actions need your consent once per task, one action at a time. Consent lasts until
  the task is finished, the goal changes or you take over.
- Actions that look like deleting, sending or paying are asked about **one at a time**, even
  after you allowed the task. CHERRY judges this from control names, keys, the kind of app
  and the model's own warning. It matches English names only and cannot name controls in
  apps that draw their own interface, so do not rely on it as a guarantee.
- A **Stop CHERRY** button stays at the bottom of the screen while CHERRY works or waits for
  your click. Pressing it, pressing `Esc`, or moving the mouse while CHERRY is driving pauses
  it; say "continue" to resume.
- Input is refused if the active window changed since CHERRY last looked.
- Untrusted MCP writes, and external or destructive calls, are approved one by one.
- MCP servers describe their own tools as read-only or destructive; CHERRY relies on those
  hints, so only add servers you trust to describe themselves honestly.
- Arbitrary code execution is disabled.
- Custom local MCP servers run with your user account's permissions.
- The screenshot of the target window is sent to your model provider only while
  **Include window screenshot** is checked. Control names are sent either way.

## Current limits

- Voice needs an ElevenLabs key (an OpenAI provider also works for speech input only).
  Replies are spoken after they are complete, not while they are being written.
- A study room reaches only the same local network. Joining over the internet needs a
  tunnel or relay, which CHERRY does not provide.
- The flow shield holds only CHERRY's own interruptions (reminders wait at most ten
  minutes). It does not mute Windows notifications; use Do Not Disturb for those.
- A portal pauses while its window is minimised, and some protected video draws black.
- Only flows made entirely of clicks on named controls, keys and typing in one app can
  become skills.
- OAuth browser handshakes are not automatic. Remote MCP bearer tokens are supported.
- Detection of risky clicks is best effort; see Safety.
- Memory is a recent-history list, not a search over everything you have ever asked.

<!-- whackiest:start -->
<!-- Generated for a desktop application (mentions windows app; uses Qt (PySide6)). Edit outside these markers; this block is rewritten automatically. -->

## Overview

A Windows-first cursor-side MCP companion

**Category:** Desktop application

## Usage

| Command | What it does |
|---|---|
| `cherry` | runs cherry.__main__:main |

## Integrations

- Model Context Protocol
- GitHub Actions: Test and deploy
- GitHub Actions: Personalised README

## Tech stack

| Area | Used here |
|---|---|
| Languages | Python (18,884 lines), HTML (294 lines) |
| Desktop | Qt (PySide6) |
| Integration | Model Context Protocol |
| Security | system keyring |
| Test | pytest |
| Tool | Ruff |

## Configuration

Environment variables read by the code:

- `ANTHROPIC_API_KEY`
- `OPENAI_API_KEY`
- `WHACK_AI`
- `WHACK_MODEL`

## Testing

29 test files, run with pytest.

<!-- whackiest:end -->
