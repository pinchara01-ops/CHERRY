import sys
from pathlib import Path

from cherry.self_test import run_self_test


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        return run_self_test(Path(sys.argv[2]))
    from cherry.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())

