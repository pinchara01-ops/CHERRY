"""Copy the website, marking which commit it was built from.

    python scripts/stamp_site.py <output folder> <commit sha>
"""

import json
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "site"
MARKER = "<!--BUILD-->"


def stamp(output: Path, commit: str, now: datetime | None = None) -> None:
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        raise ValueError("The commit must be a git SHA.")
    now = now or datetime.now(UTC)
    shutil.copytree(SOURCE, output, dirs_exist_ok=True)
    page = output / "index.html"
    text = page.read_text(encoding="utf-8")
    if MARKER not in text:
        raise ValueError(f"index.html has no {MARKER} marker.")
    label = f" Build {commit[:7]}, deployed {now:%d %b %Y %H:%M} UTC."
    page.write_text(text.replace(MARKER, label), encoding="utf-8", newline="\n")
    version = {"commit": commit, "deployed": now.isoformat(timespec="seconds")}
    (output / "version.json").write_text(json.dumps(version), encoding="utf-8")


if __name__ == "__main__":
    stamp(Path(sys.argv[1]), sys.argv[2])
    print(f"Stamped {sys.argv[2][:7]} into {sys.argv[1]}")
