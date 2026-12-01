"""python -m cherry.reel clip1.mp4 clip2.mp4 --music song.mp3 --text "..." -o out.mp4"""

import argparse
import sys
from pathlib import Path

from cherry.reel.media import MediaError
from cherry.reel.plan import GRADES
from cherry.reel.render import SIZES, Job, render


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cherry.reel", description="Beat-synced reel edit.")
    parser.add_argument("clips", nargs="+", type=Path, help="videos or pictures, in order")
    parser.add_argument("-o", "--output", type=Path, default=Path("cherry-reel.mp4"))
    parser.add_argument("--music", type=Path, help="sound to cut to (default: first clip's)")
    parser.add_argument("--text", default="", help='phrases split by "|", e.g. "go | stack: '
                        'no way back | type: my city"')
    parser.add_argument("--handle", default="", help="name for the end card")
    parser.add_argument("--grade", choices=GRADES, default="bright-film")
    parser.add_argument("--shape", choices=SIZES, default="")
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--preview", action="store_true", help="half size, quicker")
    options = parser.parse_args(argv)
    job = Job(
        tuple(options.clips), options.output, options.music, options.text, options.handle,
        options.grade, options.shape, options.seconds, 0.5 if options.preview else 1.0,
    )
    try:
        plan = render(job, progress=lambda message: print(message, flush=True))
    except (MediaError, ValueError, OSError) as error:
        print(f"cherry.reel: {error}", file=sys.stderr)
        return 2
    print(f"Wrote {job.output} - {len(plan.segments)} shots, {len(plan.beats)} spikes found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
