"""python -m cherry.reel clip1.mp4 clip2.mp4 --music song.mp3 --text "..." """

import argparse
import sys
from pathlib import Path

from cherry.reel.davinci import SCRIPT_NAME, SIZES, Job, prepare
from cherry.reel.media import MediaError
from cherry.reel.plan import GRADES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cherry.reel", description="Prepare a beat-synced edit for DaVinci Resolve."
    )
    parser.add_argument("clips", nargs="+", type=Path, help="videos or pictures, in order")
    parser.add_argument("--output-folder", type=Path, help="where Resolve renders to")
    parser.add_argument("--music", type=Path, help="sound to cut to (default: first clip's)")
    parser.add_argument("--text", default="", help='phrases split by "|", e.g. "go | stack: '
                        'no way back | type: my city"')
    parser.add_argument("--handle", default="", help="name for the end card")
    parser.add_argument("--grade", choices=GRADES, default="bright-film")
    parser.add_argument("--shape", choices=SIZES, default="")
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--no-render", action="store_true", help="build the timeline only")
    options = parser.parse_args(argv)
    job = Job(
        tuple(options.clips),
        options.output_folder or options.clips[0].resolve().parent / "cherry-edits",
        options.music, options.text, options.handle, options.grade, options.shape,
        options.seconds, not options.no_render,
    )
    try:
        ready = prepare(job, progress=lambda message: print(message, flush=True))
    except (MediaError, ValueError, OSError) as error:
        print(f"cherry.reel: {error}", file=sys.stderr)
        return 2
    print(f"{len(ready.plan.segments)} shots on {len(ready.plan.beats)} spikes.")
    print(f"Now in DaVinci Resolve choose Workspace > Scripts > {SCRIPT_NAME}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
