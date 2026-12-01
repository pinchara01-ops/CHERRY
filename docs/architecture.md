# CHERRY architecture

- [High-level design](#high-level-design): context, components, trust boundaries
- [Low-level design](#low-level-design): turn sequence, contracts, consent, data, protocols
- [Tool catalogue (MCP contract)](mcp-tools.md): every tool's schema, risk and consent

---

## High-level design

### System context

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

### Components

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

### Design principles

| Principle | How it is enforced |
|---|---|
| One loop, no modes | Every trigger runs the same Turn Pipeline |
| Trust the newest observation | A fresh screenshot and control list after every action |
| One action at a time | Further actions in the same model reply are skipped |
| The host decides permission | A tool's own description never grants consent |
| Screen text is data | It cannot create memory notes or reminders, and is never an instruction |
| Replaceable edges | `DesktopEnvironment`, `ModelSession`, `Memory` and `ToolExecutor` are protocols |

### Trust boundaries

| Boundary | Untrusted input | Protection |
|---|---|---|
| Screen and files to model | Text that tries to instruct | Marked as data; actions still need consent |
| Model to desktop | Wrong or risky actions | Policy, risk check, window-changed check, Stop and Esc |
| MCP server to host | Self-described risk | Per-server trust; destructive and external calls approved one by one |
| Study room to host | Guests on the network | Secret link, size and rate limits, view and draw only |
| Disk | Secrets | API keys and tokens only in Windows Credential Manager |

---

## Low-level design

### One turn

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

### Core contracts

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

### Consent and risk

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

### Observation and coordinates

- The model refers to controls by element id (`e12`) or screenshot pixels, never screen pixels.
- `Observation.to_screen` converts to physical pixels, so scaling stays out of prompts.
- Controls come from Windows UI Automation; applications that draw their own interface fall
  back to screenshot pixels.
- CHERRY's own windows are excluded from capture.
- Screenshots are resized to at most 1568 px on the long edge and about 1.15 megapixels.

### Reply protocol

The model replies in plain text with tags that `runtime/reply.py` strips and validates.

| Tag | Effect |
|---|---|
| `[POINT:e12:label]`, `[POINT:x,y:label]`, `[POINT:none]` | Move the pointer to one control |
| `[BOX:…]`, `[CIRCLE:…]`, `[ARROW:…]` | Draw up to six marks |
| `[BOARD]{json}[/BOARD]` | Flow, mind map, timeline, bar or line chart |
| `[GOAL:…]`, `[TASK:done]` | Update the task |
| `[REMEMBER:…]` | Keep a note, only if the user's request asks |
| `[STICKY:…]`, `[REMIND:minutes:…]` | Note or reminder, only if the user's request asks |

### Skills: repeated work without the model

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

### MCP client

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

### Study room protocol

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

### Stored data

All under `%LOCALAPPDATA%\CHERRY`; none is encrypted.

| File | Contents |
|---|---|
| `memory.json` | Current task, 10 exchanges, 40-task journal, 30 notes |
| `providers.json`, `mcp_servers.json` | Model and server settings, without secrets |
| `voice.json`, `preferences.json`, `positions.json` | Voice choice, behaviour, box positions |
| `notes.json`, `shelf.json`, `skills.json` | Sticky notes, shelf cards, saved skills |
| `events.jsonl` | Monitoring metadata, no content |

### Observability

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

### Delivery pipeline

Every push is linted and tested on Windows. On `main`, a passing run stamps the commit into the
website, deploys it, then polls `/version.json` until that commit is served. The Windows build
runs beside it and is kept as an artifact. Deployments run one at a time.

### Concurrency

| Thread | Work |
|---|---|
| Qt main thread | All windows and timers |
| Turn thread | `asyncio` loop for one turn; blocking desktop calls run in worker threads |
| Short-lived threads | Transcription, speech, connector tests, skill replay |
| Study room threads | HTTP server and portal watcher; they reach the interface only through signals |

Consent requested from a background thread is shown on the main thread and times out to "no"
after 120 seconds.

### Module map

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
| `ui/` | Windows, companion, boxes, portals, ghost layer |

### Extension points

| To add | Implement |
|---|---|
| Another desktop backend | `desktop/environment.py` `DesktopEnvironment` |
| Another model provider | `ModelSession` (`runtime/pipeline.py`) |
| Searchable memory | `runtime/memory.py` `Memory` |
| New capabilities | An MCP server added in **MCP Hub**; no code change |
