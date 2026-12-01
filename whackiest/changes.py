"""Read what is staged, leaving out anything that looks like a secret."""

import re
import subprocess
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

MAXIMUM_PATCH_LINES = 600
"""Lines of one file's patch that are examined."""

SECRET_FILES = (
    ".env*", "*.env", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*",
    "*credential*", "*secret*", "*.kdbx", "auth.json",
)
GENERATED_FILES = (
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Cargo.lock", "*.min.js", "*.min.css", "*.map",
)
_SECRETS = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|sk_[0-9a-f]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
_ASSIGNED = re.compile(
    r"""(?i)((?:api[_-]?key|secret|token|passw(?:or)?d)\w*["']?\s*[:=]\s*)(["'])[^"']{6,}\2"""
)


def redact(text: str) -> str:
    return _ASSIGNED.sub(r"\1\2[redacted]\2", _SECRETS.sub("[redacted]", text))


def _matches(path: str, patterns: tuple[str, ...]) -> bool:
    name = path.rsplit("/", 1)[-1].casefold()
    return any(fnmatch(name, pattern.casefold()) for pattern in patterns)


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str
    """A added, M modified, D deleted, R renamed."""
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    old_path: str = ""
    added_count: int = 0
    removed_count: int = 0
    secret: bool = False
    generated: bool = False

    @property
    def weight(self) -> int:
        """How much this file counts: changed lines, within limits."""

        if self.generated:
            return 1
        return max(3, min(200, self.added_count + self.removed_count))


def git(arguments: list[str], root: Path) -> str:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *arguments],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"git {arguments[0]} failed")
    return result.stdout


def staged_changes(root: Path) -> list[FileChange]:
    listing = git(["diff", "--cached", "--name-status", "-M", "-z"], root).split("\0")
    changes: list[FileChange] = []
    index = 0
    while index < len(listing) and listing[index]:
        status = listing[index][0]
        if status in "RC":
            old, path = listing[index + 1], listing[index + 2]
            index += 3
        else:
            old, path = "", listing[index + 1]
            index += 2
        changes.append(_read(root, status, path, old))
    return changes


def _read(root: Path, status: str, path: str, old: str) -> FileChange:
    secret = _matches(path, SECRET_FILES)
    generated = _matches(path, GENERATED_FILES)
    paths = [old, path] if old else [path]
    patch = git(["diff", "--cached", "-M", "--unified=0", "--no-color", "--", *paths], root)
    added: list[str] = []
    removed: list[str] = []
    added_count = removed_count = 0
    in_hunk = False
    for line in patch.splitlines():
        if line.startswith("@@"):
            in_hunk = True
        elif line.startswith("diff --git"):
            in_hunk = False
        elif in_hunk and line.startswith("+"):
            added_count += 1
            if not (secret or generated) and len(added) < MAXIMUM_PATCH_LINES:
                added.append(redact(line[1:]))
        elif in_hunk and line.startswith("-"):
            removed_count += 1
            if not (secret or generated) and len(removed) < MAXIMUM_PATCH_LINES:
                removed.append(redact(line[1:]))
    return FileChange(
        path, status, tuple(added), tuple(removed), old, added_count, removed_count,
        secret, generated,
    )
