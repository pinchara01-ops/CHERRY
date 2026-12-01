"""Find and read files without clicking, only inside folders the user has shared."""

import ast
import json
import os
import stat
import time
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path

MAXIMUM_RESULTS = 40
MAXIMUM_VISITED = 40_000
SEARCH_SECONDS = 8.0
MAXIMUM_READ = 30_000
MAXIMUM_SEARCHED_FILE = 1_000_000

SKIPPED_FOLDERS = {
    "node_modules",
    "__pycache__",
    "venv",
    "dist",
    "build",
    "appdata",
    "$recycle.bin",
    "system volume information",
}
# Likely to hold passwords or keys, so never listed, searched or read.
SECRET_PATTERNS = (
    ".env*",
    "*.env",
    "*.pem",
    "*.key",
    "*.pfx",
    "*.p12",
    "*.kdbx",
    "id_rsa*",
    "id_ed25519*",
    "*credential*",
    "*secret*",
    "*password*",
    "*token*.json",
    "auth.json",
)
# OneDrive and similar keep these in the cloud; opening one would download it.
CLOUD_ONLY = 0x00001000 | 0x00040000 | 0x00400000


def is_secret(name: str) -> bool:
    lowered = name.casefold()
    return any(fnmatch(lowered, pattern) for pattern in SECRET_PATTERNS)


def _is_cloud_only(information: os.stat_result) -> bool:
    return bool(getattr(information, "st_file_attributes", 0) & CLOUD_ONLY)


class SharedFolders:
    """The list of folders CHERRY may look in; in memory unless given a file."""

    def __init__(self, store: Path | None = None) -> None:
        self.store = store
        self.folders: list[Path] = []
        if store and store.exists():
            try:
                saved = json.loads(store.read_text(encoding="utf-8"))
                self.folders = [Path(item) for item in saved.get("folders", [])]
            except (OSError, ValueError, AttributeError, TypeError):
                self.folders = []  # Unreadable means nothing is shared.

    @classmethod
    def persistent(cls) -> "SharedFolders":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "folders.json")

    def add(self, folder: Path) -> None:
        resolved = folder.resolve()
        if not resolved.is_dir():
            raise ValueError("That folder does not exist.")
        if resolved.parent == resolved:
            raise ValueError("Share a folder rather than a whole drive.")
        if resolved not in self.folders:
            self.folders.append(resolved)
            self._save()

    def remove(self, folder: Path) -> None:
        self.folders = [item for item in self.folders if item != folder]
        self._save()

    def _save(self) -> None:
        if not self.store:
            return
        self.store.parent.mkdir(parents=True, exist_ok=True)
        payload = {"folders": [str(item) for item in self.folders]}
        temporary = self.store.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
        temporary.replace(self.store)

    def resolve(self, path: str) -> Path:
        """A real path inside a shared folder, or an error. Links cannot lead outside."""

        candidate = Path(path)
        if not candidate.is_absolute():
            raise ValueError("Give the full path, as returned by a search or listing.")
        resolved = candidate.resolve()
        for folder in self.folders:
            root = folder.resolve()
            if resolved == root or root in resolved.parents:
                inside = resolved.relative_to(root).parts
                if any(is_secret(part) or part.startswith(".") for part in inside):
                    raise ValueError("Hidden or secret-looking items are off limits.")
                return resolved
        raise ValueError("That path is not inside a shared folder.")

    def walk(self) -> Iterator[tuple[Path, os.stat_result]]:
        """Every visible file and folder, nearest first, within a time and size budget."""

        deadline = time.monotonic() + SEARCH_SECONDS
        queue = [folder for folder in self.folders if folder.is_dir()]
        visited = 0
        while queue:
            current = queue.pop(0)
            try:
                entries = sorted(os.scandir(current), key=lambda item: item.name.casefold())
            except OSError:
                continue
            for entry in entries:
                visited += 1
                if visited > MAXIMUM_VISITED or time.monotonic() > deadline:
                    return
                if entry.name.startswith(".") or is_secret(entry.name):
                    continue
                try:
                    information = entry.stat(follow_symlinks=False)
                    if entry.is_symlink() or stat.S_ISLNK(information.st_mode):
                        continue
                    folder = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                path = Path(entry.path)
                if folder:
                    if entry.name.casefold() in SKIPPED_FOLDERS:
                        continue
                    queue.append(path)
                yield path, information

    def find(self, name: str = "", containing: str = "") -> str:
        """Search by words in the name, and optionally by text inside the file."""

        words = name.casefold().split()
        needle = containing.casefold().strip()
        if not words and not needle:
            raise ValueError("Give a name to look for, text to look for, or both.")
        matches: list[dict] = []
        for path, information in self.walk():
            label = path.name.casefold()
            if any(word not in label for word in words):
                continue
            entry = {"path": str(path), "kind": "folder" if path.is_dir() else "file"}
            if needle:
                line = self._first_line(path, information, needle)
                if line is None:
                    continue
                entry["matching_line"] = line
            else:
                entry["modified"] = time.strftime("%Y-%m-%d", time.localtime(information.st_mtime))
            matches.append(entry)
            if len(matches) >= MAXIMUM_RESULTS:
                break
        return json.dumps(
            {"matches": matches, "more_may_exist": len(matches) >= MAXIMUM_RESULTS},
            ensure_ascii=False,
        )

    @staticmethod
    def _first_line(path: Path, information: os.stat_result, needle: str) -> str | None:
        if (
            not stat.S_ISREG(information.st_mode)
            or information.st_size > MAXIMUM_SEARCHED_FILE
            or _is_cloud_only(information)
        ):
            return None
        try:
            data = path.read_bytes()
        except OSError:
            return None
        if b"\0" in data[:4096]:
            return None
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if needle in line.casefold():
                return f"{number}: {line.strip()[:200]}"
        return None

    def listing(self, path: str = "") -> str:
        if not path:
            shared = [str(folder) for folder in self.folders]
            return json.dumps({"shared_folders": shared}, ensure_ascii=False)
        folder = self.resolve(path)
        if not folder.is_dir():
            raise ValueError("That is not a folder.")
        names = [
            entry.name + ("\\" if entry.is_dir() else "")
            for entry in sorted(os.scandir(folder), key=lambda item: item.name.casefold())
            if not entry.name.startswith(".") and not is_secret(entry.name)
        ]
        return json.dumps(
            {"folder": str(folder), "items": names[:200], "total": len(names)}, ensure_ascii=False
        )

    def _text(self, path: str) -> tuple[Path, str]:
        file = self.resolve(path)
        if not file.is_file():
            raise ValueError("That is not a file.")
        information = file.stat()
        if _is_cloud_only(information):
            raise ValueError("That file is stored only in the cloud. Open it once to download it.")
        with file.open("rb") as handle:
            data = handle.read(MAXIMUM_READ * 4)
        if b"\0" in data[:4096]:
            raise ValueError(
                "That is not a plain text file (PDF, Office and media files cannot be read "
                "this way). Open it so it is on screen instead."
            )
        return file, data.decode("utf-8", "replace")

    def read(self, path: str) -> str:
        file, text = self._text(path)
        cut = len(text) > MAXIMUM_READ
        note = "\n... [only the beginning is shown]" if cut else ""
        return f"CONTENTS OF {file}:\n{text[:MAXIMUM_READ]}{note}"

    def outline(self, path: str) -> str:
        """Classes and functions of a Python file, from its syntax tree."""

        file = self.resolve(path)
        if file.suffix.casefold() != ".py":
            raise ValueError("Outlines are available for Python files; read other files.")
        file, text = self._text(path)
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            raise ValueError(f"The file could not be parsed: {error.msg}") from error
        lines: list[str] = []

        def visit(node: ast.AST, depth: int) -> None:
            for child in getattr(node, "body", []):
                if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                    kind = "class" if isinstance(child, ast.ClassDef) else "def"
                    lines.append(f"{'  ' * depth}{kind} {child.name}  (line {child.lineno})")
                    visit(child, depth + 1)

        visit(tree, 0)
        return f"OUTLINE OF {file}:\n" + ("\n".join(lines) or "no classes or functions")
