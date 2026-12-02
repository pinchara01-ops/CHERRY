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

- [High-level design](#high-level-design): system context, components, principles, trust
- [Low-level design](#low-level-design): turn sequence, contracts, consent, protocols, data
- [Tool surface](#tool-surface) and the full [tool catalogue](docs/mcp-tools.md)

### Tool surface

| Tool group | Tools | Asks you first |
|---|---|---|
| Screen | `desktop_list_windows`, `desktop_wait`, `desktop_activate_window`, `desktop_click`, `desktop_type_text`, `desktop_press_keys` | Actions: once per task; delete, send or pay: every time |
| Windows | `desktop_look_at_window` | Every time |
| Files | `files_find`, `files_list`, `files_read`, `files_outline`, `files_show` | Only folders you share |
| Video | `reel_edit` | Every time; only files in shared folders |
| External | Any `stdio` or Streamable HTTP MCP server | By risk and trust |

Built-in tools use the MCP tool contract and run inside CHERRY; external servers are called
over the Model Context Protocol.

### High-level design

#### System context

```mermaid
flowchart LR
    user([User])
    subgraph pc["Windows PC"]
        cherry["CHERRY desktop app"]
        apps["Other applications"]
        stdio["Local MCP servers<br/>(stdio)"]
        disk[("Local data<br/>+ Credential Manager")]
    end
    model["Model provider<br/>OpenAI / Anthropic / Ollama"]
    voice["ElevenLabs<br/>speech in and out"]
    remote["Remote MCP servers<br/>(Streamable HTTP)"]
    mates([Classmates on the<br/>same network])

    user -- "type, talk, click" --> cherry
    cherry -- "observe, point, act" --> apps
    cherry -- "screenshot, controls, request" --> model
    cherry -- "recordings, reply text" --> voice
    cherry -- "tools/list, tools/call" --> stdio
    cherry -- "tools/list, tools/call" --> remote
    cherry <--> disk
    cherry -- "drawings, portal" --> mates
    mates -- "pointer, sketch" --> cherry
```

Ollama runs on the same PC; the other providers, ElevenLabs and remote servers are network
services that receive only what the arrows name.

#### Components

```mermaid
flowchart TB
    subgraph surface["Interaction layer  (ui/)"]
        triggers["Palette, voice, companion,<br/>main window, pointed-control click"]
        outputs["Instructions, pointer, drawings,<br/>whiteboard, sticky notes, speech"]
        extras["Shelf, portals, study room,<br/>ghost hands, flow shield"]
    end
    subgraph runtime["Agent runtime  (runtime/)"]
        pipeline["Turn Pipeline"]
        memory["Memory"]
        policy["Policy + safety"]
        skills["Skill recorder and replay"]
    end
    subgraph tools["Tool layer"]
        screen["Screen and window tools"]
        files["File tools"]
        mcp["MCP client"]
    end
    subgraph platform["Platform layer"]
        desktop["Desktop environment<br/>capture, UI Automation, input"]
        providers["Model sessions"]
        sharing["Study room server"]
    end

    triggers --> pipeline
    extras --> pipeline
    pipeline --> outputs
    pipeline <--> memory
    pipeline --> policy
    pipeline <--> providers
    pipeline --> screen & files & mcp
    screen --> desktop
    skills --> policy
    skills --> desktop
    pipeline --> skills
    extras --> sharing
```

#### Design principles

| Principle | How it is enforced |
|---|---|
| One loop, no modes | Every trigger runs the same Turn Pipeline |
| Trust the newest observation | A fresh screenshot and control list after every action |
| One action at a time | Further actions in the same model reply are skipped |
| The host decides permission | A tool's own description never grants consent |
| Screen text is data | It cannot create memory notes or reminders, and is never an instruction |
| Replaceable edges | `DesktopEnvironment`, `ModelSession`, `Memory` and `ToolExecutor` are protocols |

#### Trust boundaries

| Boundary | Untrusted input | Protection |
|---|---|---|
| Screen and files to model | Text that tries to instruct | Marked as data; actions still need consent |
| Model to desktop | Wrong or risky actions | Policy, risk check, window-changed check, Stop and Esc |
| MCP server to host | Self-described risk | Per-server trust; destructive and external calls approved one by one |
| Study room to host | Guests on the network | Secret link, size and rate limits, view and draw only |
| Disk | Secrets | API keys and tokens only in Windows Credential Manager |


### Low-level design

#### One turn

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant P as TurnPipeline
    participant D as DesktopEnvironment
    participant M as Memory
    participant S as ModelSession
    participant G as Policy and safety
    participant T as Tool executor

    U->>P: request (+ attachments, pictures)
    P->>M: begin_turn(request)
    P->>D: observe()
    D-->>P: screenshot, window, controls
    P->>T: tools for this application
    P->>S: start(system prompt, task, observation, history)
    loop while the model calls tools (at most 12 steps)
        S-->>P: tool calls
        P->>G: assess risk, evaluate policy
        opt consent needed
            G->>U: approve?
            U-->>G: yes / no
        end
        P->>T: execute one state-changing call
        P->>D: settle(), observe()
        P->>S: continue_with_results(results, new observation)
    end
    S-->>P: final text and tags
    P->>D: move pointer
    P->>M: remember(exchange)
    P-->>U: TurnResult
```

`runtime/pipeline.py` owns this loop. Setting the turn's stop event from any thread cancels a
slow model or connector call, not only the next step.

#### Core contracts

```mermaid
classDiagram
    class ToolDefinition {
        name
        description
        input_schema
        risk : ToolRisk
        source
        trusted
    }
    class ToolCall {
        id
        name
        arguments
    }
    class ToolCallResult {
        call_id
        name
        output
        is_error
    }
    class Observation {
        window_handle
        application
        title
        bounds : Rect
        image
        elements : UiElement
    }
    class DesktopEnvironment {
        <<protocol>>
        observe()
        look_at_window(handle)
        click(x, y, button, count)
        type_text(text)
        press_keys(keys)
        takeover_reason()
    }
    class ModelSession {
        <<protocol>>
        start()
        continue_with_results()
    }
    class TurnResult {
        text
        status
        point
        shapes
        board
        stickies
        flow
    }
    ToolDefinition <.. ToolCall : names
    ToolCall <.. ToolCallResult : answers
    DesktopEnvironment ..> Observation
    ModelSession ..> ToolCall
    ToolCallResult ..> ModelSession
    Observation ..> TurnResult
```

`source` routes a call: `desktop` and `windows` to the desktop environment, `files` to the
file executor, `mcp:<server id>` to the MCP client.

#### Consent and risk

```mermaid
flowchart TD
    call["Proposed tool call"] --> risky{"Looks like delete,<br/>send or pay?"}
    risky -- yes --> never0{"Screen setting<br/>is Never?"}
    never0 -- no --> each["Ask about this one action"]
    each -- no --> deny
    each -- yes --> same{"Target unchanged<br/>after the question?"}
    same -- yes --> run["Execute"]
    same -- no --> redo["Reopen and retry;<br/>approval is kept for that exact action"]
    never0 -- yes --> deny
    risky -- no --> code{"Arbitrary code?"}
    code -- yes --> deny["Deny"]
    code -- no --> read{"Read only?"}
    read -- yes --> run
    read -- no --> never{"Screen action and<br/>setting is Never?"}
    never -- yes --> deny
    never -- no --> ok{"Already approved,<br/>or trusted non-screen write?"}
    ok -- yes --> run
    ok -- no --> ask["Ask: screen actions once per task,<br/>others every call"]
    ask -- yes --> run
    ask -- no --> deny
```

The policy is `core/policy.py`; the delete, send and pay detector is `runtime/safety.py`. The
detector matches English control names, keys and application kinds, plus the model's own
warning. It reduces risk and is not a guarantee.

#### Observation and coordinates

- The model refers to controls by element id (`e12`) or screenshot pixels, never screen pixels.
- `Observation.to_screen` converts to physical pixels, so scaling stays out of prompts.
- Controls come from Windows UI Automation; applications that draw their own interface fall
  back to screenshot pixels.
- CHERRY's own windows are excluded from capture.
- Screenshots are resized to at most 1568 px on the long edge and about 1.15 megapixels.

#### Reply protocol

The model replies in plain text with tags that `runtime/reply.py` strips and validates.

| Tag | Effect |
|---|---|
| `[POINT:e12:label]`, `[POINT:x,y:label]`, `[POINT:none]` | Move the pointer to one control |
| `[BOX:…]`, `[CIRCLE:…]`, `[ARROW:…]` | Draw up to six marks |
| `[BOARD]{json}[/BOARD]` | Flow, mind map, timeline, bar or line chart, or a 3D scene |
| `[GOAL:…]`, `[TASK:done]` | Update the task |
| `[REMEMBER:…]` | Keep a note, only if the user's request asks |
| `[STICKY:…]`, `[REMIND:minutes:…]` | Note or reminder, only if the user's request asks |

#### Skills: repeated work without the model

```mermaid
stateDiagram-v2
    [*] --> Recorded: finished task, every step repeatable
    Recorded --> Recorded: fewer than 3 identical runs
    Recorded --> Offered: third identical run
    Offered --> Saved: user names it
    Offered --> Refused: user declines
    Saved --> Replaying: user says run name
    Replaying --> Saved: all steps found and done
    Replaying --> Saved: stopped - control missing, wrong app,<br/>refusal, Esc or mouse
```

A repeatable step is a click on a named control, a key press or typed text, all in one
application. Text that differed between runs is asked for at replay. Replay finds controls by
role and name and passes the same risk check as a model action.

#### MCP client

```mermaid
sequenceDiagram
    participant P as TurnPipeline
    participant R as McpRegistry
    participant C as MCP client
    participant S as MCP server

    P->>R: servers matching the application
    par each matching server
        C->>S: initialize
        C->>S: tools/list
        S-->>C: tools and annotations
    end
    C-->>P: namespaced ToolDefinitions + warnings
    P->>C: execute(tool, arguments)
    C->>S: initialize, tools/call
    S-->>C: result
    C-->>P: text, at most 12,000 characters
```

Sessions are opened per operation, so no server process is kept alive between turns. The MCP
library is imported only when a connector is used: if Windows blocks one of its components,
connectors switch off and CHERRY still runs.

#### Study room protocol

All paths start with `/room/<random token>`; anything else returns 404.

| Method and path | Body or reply | Limits |
|---|---|---|
| `GET /` | Viewer page | |
| `GET /state` | Version, whiteboard and highlight pictures, caption, ghost permission | |
| `GET /portal?after=n` | Newest portal picture, or only the version | |
| `POST /point` | `{x, y}` as fractions | 200 bytes, 2 per second |
| `POST /pointer` | `{id, name, on, x, y}` | 300 bytes, 20 per second per guest, 403 unless allowed |
| `POST /stroke` | `{id, name, on, points}` | 8,000 bytes, 200 points, 403 unless allowed |

At most six guests send ghost input at once. The room is plain HTTP for a trusted local
network; it is off until opened and ends when closed.

#### Stored data

All under `%LOCALAPPDATA%\CHERRY`; none is encrypted.

| File | Contents |
|---|---|
| `memory.json` | Current task, 10 exchanges, 40-task journal, 30 notes |
| `providers.json`, `mcp_servers.json` | Model and server settings, without secrets |
| `voice.json`, `preferences.json`, `positions.json` | Voice choice, behaviour, box positions |
| `notes.json`, `shelf.json`, `skills.json` | Sticky notes, shelf cards, saved skills |
| `events.jsonl` | Monitoring metadata, no content |

#### Observability

```mermaid
flowchart LR
    app["Turns, tools, voice,<br/>skills, user actions"] -- "record(metadata)" --> telemetry["Telemetry<br/>ring buffer"]
    telemetry --> log[("events.jsonl<br/>1 MB, rotated")]
    telemetry --> server["Dashboard server<br/>127.0.0.1 only"]
    room["Study room viewers"] --> server
    server -- "GET /data every second" --> browser["Browser"]
```

An event is `{at, kind, name, outcome, milliseconds, error type}`; names are filtered to plain
characters. Tool calls are reported as they happen. Requests whose `Host` is not
`127.0.0.1` or `localhost` are refused, so another website cannot read the data.

#### Delivery pipeline

Every push is linted and tested on Windows. On `main`, a passing run stamps the commit into the
website, deploys it, then polls `/version.json` until that commit is served. The Windows build
runs beside it and is kept as an artifact. Deployments run one at a time.

#### Repository tools

```mermaid
flowchart LR
    staged["git add"] --> hook["Commit hooks<br/>whackiest/hooks.py"]
    hook --> classify["Classify staged diff<br/>rules, optional model"]
    classify --> message["Suggested message<br/>you edit and approve"]
    push["Push to main"] --> action["README action"]
    action --> scan["Scan repository<br/>and problem statement"]
    scan --> category["Choose category<br/>and fitting sections"]
    category --> readme["Rewrite only the<br/>marked README block"]
```

The hooks and generator use only the Python standard library, so they work in other
repositories. Details: [docs/whackiest.md](docs/whackiest.md).

#### Concurrency

| Thread | Work |
|---|---|
| Qt main thread | All windows and timers |
| Turn thread | `asyncio` loop for one turn; blocking desktop calls run in worker threads |
| Short-lived threads | Transcription, speech, connector tests, skill replay |
| Study room threads | HTTP server and portal watcher; they reach the interface only through signals |

Consent requested from a background thread is shown on the main thread and times out to "no"
after 120 seconds.

#### Module map

| Path | Responsibility |
|---|---|
| `core/` | Observation, tool, policy, drawing and whiteboard models |
| `runtime/` | Turn Pipeline, memory, tools, safety, skills, notes, shelf, flow detection |
| `desktop/` | Windows and fake environments, capture, UI Automation, input, overlays |
| `providers/` | Model sessions, provider and voice settings, ElevenLabs |
| `integrations/` | MCP configuration, registry, discovery and execution |
| `files/` | Shared-folder search and reading |
| `sharing/` | Study room server, viewer page and pictures |
| `observability/` | Event log, metrics and dashboard |
| `../../whackiest/` | Commit hooks and README generator |
| `ui/` | Windows, companion, boxes, portals, ghost layer |

#### Extension points

| To add | Implement |
|---|---|
| Another desktop backend | `desktop/environment.py` `DesktopEnvironment` |
| Another model provider | `ModelSession` (`runtime/pipeline.py`) |
| Searchable memory | `runtime/memory.py` `Memory` |
| New capabilities | An MCP server added in **MCP Hub**; no code change |

## Observability

Press **Live dashboard** in CHERRY (or pick it in the companion menu). A browser on the same
computer opens `http://127.0.0.1:8765/` and updates every second:

| Shown | Meaning |
|---|---|
| Requests per minute | Everything CHERRY did: model requests, tool calls, voice, skills and your clicks |
| Failed requests and error rate | Failures in the last hour and as a percentage (also for the last minute), with a chart for the last five minutes |
| Latency | Average, median and 95th percentile, overall and for model requests; consent waiting excluded |
| Active users and devices | This computer plus devices watching an open study room |
| Live log | Time, kind, action, outcome and duration |

**Sharing it.** Pick **Share dashboard link** in the companion menu and confirm. CHERRY copies a
read-only link such as `http://192.168.x.x:PORT/s/<secret>/` for devices on the same network;
without the secret path nothing is served, and picking the item again turns sharing off. The
shared page shows only counts, errors and timings.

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
  It draws flowcharts, mind maps, timelines, bar and line charts, and **3D scenes** (molecules, orbits,
  anatomy, buildings, geometry: press **Open 3D view** to turn and zoom it in your browser,
  drawn locally with a bundled three.js, nothing loaded from the internet), and **Next** continues the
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
- **Reel editor:** share the folder holding your clips and say "I shot a video, edit it like
  that". CHERRY finds the audio spikes; **DaVinci Resolve** builds the timeline, grades it,
  animates the type, flashes and light rays in Fusion, and renders. See
  [docs/reel-editor.md](docs/reel-editor.md)
- Shows more than it says: the pointer glides to the control, which is boxed, and a drag or
  move is drawn as an arrow that the pointer traces without pressing anything
- Spoken instructions are kept to a sentence or two and stop when you click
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
<!-- Generated for a desktop application (mentions desktop; uses Qt (PySide6)). Edit outside these markers; this block is rewritten automatically. -->

## Overview

A Windows-first cursor-side MCP companion

**Category:** Desktop application

## Usage

| Command | What it does |
|---|---|
| `cherry` | runs cherry.__main__:main |

## Tech stack

| Area | Used here |
|---|---|
| Languages | Python (20,210 lines), HTML (294 lines) |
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

33 test files, run with pytest.

<!-- whackiest:end -->
