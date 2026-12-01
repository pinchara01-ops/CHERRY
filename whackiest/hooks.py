"""The three Git hooks, and installing them into any repository."""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from whackiest import model
from whackiest.changes import git, staged_changes
from whackiest.classify import PREFIXES, Suggestion, is_valid, suggest

HOOKS = ("pre-commit", "prepare-commit-msg", "commit-msg")
MARKER = "# installed by whackiest"


def setting(root: Path, name: str, default: bool) -> bool:
    try:
        value = git(["config", "--bool", f"whackiest.{name}"], root).strip()
    except RuntimeError:
        return default
    return value == "true"


def make_suggestion(root: Path, report: Callable[[str], None] = print) -> Suggestion:
    changes = staged_changes(root)
    result = suggest(changes)
    wanted = os.environ.get("WHACK_AI") == "1" or setting(root, "ai", False)
    if wanted and model.available():
        try:
            return model.improve(changes, result)
        except model.ModelError as error:
            report(f"whackiest: {error} Using the built-in rules.")
    return result


def summary(suggestion: Suggestion) -> str:
    lines = [
        f"Suggested: {suggestion.message}",
        f"  type: {PREFIXES[suggestion.prefix]} | confidence: {suggestion.confidence}"
        f" | from: {suggestion.method}",
    ]
    if suggestion.reason:
        lines.append(f"  because: {suggestion.reason}")
    for number, other in enumerate(suggestion.alternatives, 1):
        lines.append(f"  option {number}: {other}")
    if suggestion.split:
        lines.append("  These look like separate changes. Consider one commit each:")
        for prefix, files in suggestion.split.items():
            lines.append(f"    {prefix}: {', '.join(files[:6])}")
    return "\n".join(lines)


def say(text: str) -> None:
    print(text, file=sys.stderr)


def pre_commit(root: Path) -> int:
    """Analyse the staged changes. Never blocks a commit."""

    try:
        if staged_changes(root):
            say(summary(make_suggestion(root, say)))
    except (OSError, RuntimeError, ValueError) as error:
        say(f"whackiest: could not analyse the changes ({error}).")
    return 0


def prepare_commit_msg(root: Path, message_file: Path, source: str = "") -> int:
    """Put the suggestion in the editor, where saving it approves it."""

    if source in {"message", "merge", "squash", "commit"}:
        return 0  # the developer already wrote a message
    try:
        existing = message_file.read_text(encoding="utf-8", errors="replace")
        if any(line.strip() and not line.startswith("#") for line in existing.splitlines()):
            if source != "template":
                return 0
        suggestion = make_suggestion(root, say)
    except (OSError, RuntimeError, ValueError) as error:
        say(f"whackiest: no suggestion ({error}).")
        return 0
    notes = [
        "Edit the first line if needed, then save and close to commit.",
        "Delete it (leave the message empty) to cancel.",
        *summary(suggestion).splitlines(),
    ]
    comments = "".join(f"# {line}\n" for line in notes)
    message_file.write_text(
        f"{suggestion.message}\n\n{comments}{existing}", encoding="utf-8", newline="\n"
    )
    return 0


def first_line(message: str) -> str:
    for line in message.splitlines():
        if line.startswith("# ------------------------ >8"):
            break
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def commit_msg(root: Path, message_file: Path) -> int:
    line = first_line(message_file.read_text(encoding="utf-8", errors="replace"))
    if not line or is_valid(line):
        return 0  # Git itself refuses an empty message
    say(f"whackiest: '{line}' does not follow '<prefix>: <description>'.")
    say("  prefixes: " + ", ".join(PREFIXES))
    try:
        say("  try: " + make_suggestion(root, say).message)
    except (OSError, RuntimeError, ValueError):
        pass
    if setting(root, "enforce", True):
        say("  Commit refused. (git config whackiest.enforce false to only warn.)")
        return 1
    return 0


def review(
    root: Path,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
    commit: Callable[[str], int] | None = None,
) -> int:
    """Suggest, let the developer accept, choose or rewrite, then commit."""

    suggestion = make_suggestion(root, show)
    show(summary(suggestion))
    options = len(suggestion.alternatives)
    while True:
        choice = ask("[Enter] accept, e edit, 1-9 choose an option, q quit: ").strip().lower()
        if choice == "q":
            show("Nothing was committed.")
            return 1
        if choice == "":
            message = suggestion.message
        elif choice == "e":
            message = ask("Your message: ").strip()
        elif choice.isdigit() and 1 <= int(choice) <= options:
            message = suggestion.alternatives[int(choice) - 1]
        else:
            show("Please choose one of those.")
            continue
        if is_valid(message):
            break
        show("Use '<prefix>: <description>' with one of: " + ", ".join(PREFIXES))

    def run(text: str) -> int:
        return subprocess.run(["git", "commit", "-m", text], cwd=root, check=False).returncode

    return (commit or run)(message)


def hooks_folder(root: Path) -> Path:
    folder = Path(git(["rev-parse", "--git-path", "hooks"], root).strip())
    return folder if folder.is_absolute() else root / folder


def hook_script(name: str, tool_root: Path, python: str) -> str:
    def quoted(text: str) -> str:
        return "'" + text.replace("\\", "/").replace("'", "'\\''") + "'"

    return (
        f"#!/bin/sh\n{MARKER}\n"
        f"PYTHONPATH={quoted(str(tool_root))} PYTHONUTF8=1 "
        f'exec {quoted(python)} -m whackiest hook {name} "$@"\n'
    )


def install(root: Path, python: str | None = None, force: bool = False) -> list[str]:
    """Write the hooks. Another tool's hook is never overwritten without `force`."""

    folder = hooks_folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    tool_root = Path(__file__).resolve().parent.parent
    foreign = [
        name
        for name in HOOKS
        if (folder / name).exists()
        and MARKER not in (folder / name).read_text(encoding="utf-8", errors="replace")
    ]
    if foreign and not force:
        raise RuntimeError(
            f"These hooks already exist: {', '.join(foreign)}. Use --force to back them up "
            "and replace them."
        )
    for name in HOOKS:
        target = folder / name
        if name in foreign:
            target.replace(target.with_name(f"{name}.before-whackiest"))
        target.write_text(
            hook_script(name, tool_root, python or sys.executable),
            encoding="utf-8",
            newline="\n",
        )
        target.chmod(0o755)
    return list(HOOKS)


def uninstall(root: Path) -> list[str]:
    removed = []
    folder = hooks_folder(root)
    for name in HOOKS:
        target = folder / name
        if target.exists() and MARKER in target.read_text(encoding="utf-8", errors="replace"):
            target.unlink()
            removed.append(name)
            backup = target.with_name(f"{name}.before-whackiest")
            if backup.exists():
                backup.replace(target)
    return removed
