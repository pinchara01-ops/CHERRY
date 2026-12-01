# Reel editor (DaVinci Resolve)

Turns your clips and a track into a beat-synced edit **inside DaVinci Resolve**. Originals
are never changed.

## Needs

- DaVinci Resolve (the free edition works)
- [FFmpeg](https://ffmpeg.org) (`winget install Gyan.FFmpeg`), used only to read file details
  and listen for beats

## With CHERRY

1. Put the clips (and music) in one folder and share it in the **Files** tab.
2. Say: *"I shot some videos in my Trip folder. Edit them like a reel with the words:
   one day | no plan | type: the coast"*, and approve.
3. Open DaVinci Resolve and choose **Workspace → Scripts → CHERRY Reel** (CHERRY can click it
   for you if you let it act on screen).

## From the command line

```powershell
python -m cherry.reel clip1.mp4 clip2.mp4 --music track.mp3 --text "one day | no plan"
```

Then run the script from the same Resolve menu. Add `--no-render` to stop at the timeline.

## What happens in Resolve

| Page | What the script does |
|---|---|
| Project | Saves the open project, creates a new one at the right size and 30 fps |
| Edit | Cuts the shots on the audio spikes, lays the track, adds a red marker on every beat |
| Color | One CDL grade per shot: `bright-film`, `teal-orange` or `punchy`; black-and-white and \
red duotone accents |
| Fusion | Zoom punch on each cut; flashes, negative frames, shake, framed inset, screen-blended \
light rays; Text+ typography |
| Deliver | Renders an H.264 MP4 into `cherry-edits` beside the first clip |

Everything stays editable. Compositions are added unlocked on purpose: DaVinci silently
drops a composition that is edited while locked. A report of what succeeded is written to
`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\CHERRY\cherry-reel-report.txt`.

## Typography looks

Write `look: words` to choose; otherwise a look is picked from the phrase length.

| Look | Appearance |
|---|---|
| `word`, `punch`, `question` | Large centred word that pops in: white, red or violet |
| `giant` | One huge dark word with a small yellow tag |
| `stack` | Two heavy lines, red then blue, the second arriving on the next spike, growing |
| `type` | Letters written on in orange |
| `hollow` | Outlined, glowing letters that flash solid on each spike |
| `handle` | Red glowing name on black (end card) |

## Limits

- The free edition accepts scripts only from inside Resolve, so one menu click starts it.
- People are not cut out of the background.
- Spikes are found from loudness, not musical bars.
- Use music and footage you have the right to use.
