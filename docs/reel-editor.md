# Reel editor

Turns your clips and a track into a beat-synced edit with a colour grade and composed type.
Needs [FFmpeg](https://ffmpeg.org) (`winget install Gyan.FFmpeg`). Originals are never
changed.

## With CHERRY

1. Put the clips (and music) in one folder.
2. Share that folder in the **Files** tab.
3. Say, for example: *"I shot some videos in my Trip folder. Edit them like a reel with the
   words: one day | no plan | type: the coast"*.
4. Approve the edit. The result is saved in `cherry-edits` beside the first clip.

If you give no words, CHERRY asks for them. It does not write song lyrics.

## From the command line

```powershell
python -m cherry.reel clip1.mp4 clip2.mp4 --music track.mp3 --text "one day | no plan" -o edit.mp4
```

Add `--preview` for a quick half-size draft.

## What it does

| Step | How |
|---|---|
| Listen | Finds sudden rises in loudness, weighting kick and bass |
| Cut | On the strongest upcoming spike, 0.45 to 1.6 seconds per shot |
| Move | Every cut lands with a zoom that settles; harder spikes zoom more |
| Accent | Rotates white flash, negative frame, light rays, framed inset, black and white, red duotone and colour-split glitch |
| Grade | `bright-film`, `teal-orange` or `punchy` on every shot |
| Type | One phrase at a time, centred, starting on a cut; longer phrases hold longer |
| Finish | Optional glowing name card; sound fades out |

## Typography looks

Write `look: words` to choose; otherwise a look is picked from the phrase length.

| Look | Appearance |
|---|---|
| `word`, `punch`, `question` | Large centred word that pops in: white, red or violet |
| `giant` | One huge dark word with a small yellow tag |
| `stack` | Two heavy lines, red then blue, the second arriving on the next spike, growing |
| `type` | Letters typed on one by one in orange |
| `hollow` | Outlined, glowing letters that flash solid on each spike |
| `handle` | Red glowing name on black (end card) |

## Limits

- It does not cut people out of the background, so effects that recolour only a person are
  not included.
- Spikes are found from loudness, not musical bars; very flat audio gives evenly spaced cuts.
- It renders directly with FFmpeg, not as an editable DaVinci Resolve timeline.
- Use music and footage you have the right to use.
