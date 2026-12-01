# CHERRY character art

Put the pictures in one folder, then choose it in CHERRY: **Character** tab, **Choose
character folder**.

## Files

- Transparent PNG, square canvas, **512 x 512** (shown at 112 x 112; never above 2048)
- Same canvas, scale and foot position in every frame, feet touching the bottom edge
- One file per frame, named `state_NN.png`, for example `idle_01.png`, `idle_02.png`
- Optional `character.json`: `{"frames_per_second": 8}`

## States

| State | When it shows | Suggested frames |
|---|---|---|
| `idle` | Waiting (required; used for any missing state) | 8, breathing and blinking |
| `listening` | While you hold the talk keys | 4 |
| `thinking` | Working on a request | 6 |
| `speaking` | Reading a reply aloud | 4, mouth moving |
| `pointing` | Waiting for you to click what it pointed at | 4 |
| `offering` | Asking whether you want help | 6 |
| `happy` | A task or question is finished | 6 |
| `error` | Something failed | 4 |

Animations loop. Face the character to the left, since it sits in the bottom right corner.

A single sheet image works as a starting point too, if each row is one state and every cell
is the same size; it then gets cut into the files above.
