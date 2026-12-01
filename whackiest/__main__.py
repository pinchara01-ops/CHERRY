"""Command line: python -m whackiest <command>."""

import argparse
import os
import sys
from pathlib import Path

from whackiest import hooks, readme
from whackiest.changes import git


def repository(path: str) -> Path:
    return Path(git(["rev-parse", "--show-toplevel"], Path(path)).strip())


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="whackiest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("install", "add the Git hooks to a repository"),
        ("uninstall", "remove the Git hooks"),
        ("suggest", "show a message for the staged changes"),
        ("commit", "suggest, review and commit"),
        ("readme", "generate or update the README"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--repo", default=".", help="repository folder")
        if name == "install":
            command.add_argument("--force", action="store_true")
        if name == "readme":
            command.add_argument("--check", action="store_true", help="fail if out of date")
            command.add_argument("--dry-run", action="store_true", help="print, do not write")
            command.add_argument("--ai", action="store_true", help="use a model if a key is set")
    hook = commands.add_parser("hook", help="called by Git")
    hook.add_argument("name", choices=hooks.HOOKS)
    hook.add_argument("arguments", nargs="*")
    options = parser.parse_args(argv)

    try:
        if options.command == "hook":
            root = repository(".")
            if options.name == "pre-commit":
                return hooks.pre_commit(root)
            if options.name == "commit-msg":
                return hooks.commit_msg(root, Path(options.arguments[0]).resolve())
            source = options.arguments[1] if len(options.arguments) > 1 else ""
            return hooks.prepare_commit_msg(
                root, Path(options.arguments[0]).resolve(), source
            )
        if options.command == "readme":
            root = Path(options.repo).resolve()
            use_model = options.ai or os.environ.get("WHACK_AI") == "1"
            current, wanted = readme.build(root, use_model)
            if current == wanted:
                print("README is up to date.")
                return 0
            if options.check:
                print("README is out of date.")
                return 1
            if options.dry_run:
                print(wanted)
                return 0
            (root / "README.md").write_text(wanted, encoding="utf-8", newline="\n")
            print("README updated.")
            return 0
        root = repository(options.repo)
        if options.command == "install":
            print("Installed: " + ", ".join(hooks.install(root, force=options.force)))
        elif options.command == "uninstall":
            print("Removed: " + (", ".join(hooks.uninstall(root)) or "nothing"))
        elif options.command == "suggest":
            print(hooks.summary(hooks.make_suggestion(root)))
        else:
            return hooks.review(root)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"whackiest: {error}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nNothing was committed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
