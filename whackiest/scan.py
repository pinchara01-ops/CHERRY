"""Understand a repository from its files: what it is for and what it is made of."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from whackiest.changes import GENERATED_FILES, SECRET_FILES, _matches, git, redact

MAXIMUM_FILES = 4000
MAXIMUM_BYTES = 200_000
PROBLEM_FILES = (
    "PROBLEM_STATEMENT.md", "PROBLEM.md", "HACKATHON.md", "problem_statement.md",
    "docs/problem-statement.md", "docs/PROBLEM_STATEMENT.md",
)
SKIPPED_FOLDERS = {"node_modules", ".git", "dist", "build", ".venv", "venv", "vendor"}
LANGUAGES = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin",
    ".swift": "Swift", ".dart": "Dart", ".rb": "Ruby", ".php": "PHP", ".cs": "C#",
    ".cpp": "C++", ".c": "C", ".sol": "Solidity", ".html": "HTML", ".css": "CSS",
    ".sh": "Shell", ".ipynb": "Jupyter Notebook",
}
# dependency name -> (shown name, kind)
KNOWN = {
    "torch": ("PyTorch", "model"), "tensorflow": ("TensorFlow", "model"),
    "keras": ("Keras", "model"), "scikit-learn": ("scikit-learn", "model"),
    "transformers": ("Hugging Face Transformers", "model"),
    "xgboost": ("XGBoost", "model"), "lightgbm": ("LightGBM", "model"),
    "openai": ("OpenAI SDK", "model"), "anthropic": ("Anthropic SDK", "model"),
    "@anthropic-ai/sdk": ("Anthropic SDK", "model"), "langchain": ("LangChain", "model"),
    "pandas": ("pandas", "data"), "numpy": ("NumPy", "data"),
    "datasets": ("Hugging Face Datasets", "data"),
    "stripe": ("Stripe", "payment"), "razorpay": ("Razorpay", "payment"),
    "plaid": ("Plaid", "payment"), "plaid-python": ("Plaid", "payment"),
    "paypalrestsdk": ("PayPal", "payment"), "web3": ("Web3", "payment"),
    "ethers": ("ethers.js", "payment"),
    "react": ("React", "web"), "next": ("Next.js", "web"), "vue": ("Vue", "web"),
    "svelte": ("Svelte", "web"), "@angular/core": ("Angular", "web"),
    "express": ("Express", "web"), "flask": ("Flask", "web"), "django": ("Django", "web"),
    "fastapi": ("FastAPI", "web"), "streamlit": ("Streamlit", "web"),
    "vite": ("Vite", "tool"), "tailwindcss": ("Tailwind CSS", "web"),
    "click": ("Click", "cli"), "typer": ("Typer", "cli"), "commander": ("Commander", "cli"),
    "yargs": ("yargs", "cli"),
    "react-native": ("React Native", "mobile"), "expo": ("Expo", "mobile"),
    "pyside6": ("Qt (PySide6)", "desktop"), "pyqt6": ("Qt (PyQt6)", "desktop"),
    "electron": ("Electron", "desktop"), "tauri": ("Tauri", "desktop"),
    "mcp": ("Model Context Protocol", "integration"),
    "pytest": ("pytest", "test"), "jest": ("Jest", "test"), "vitest": ("Vitest", "test"),
    "ruff": ("Ruff", "tool"), "eslint": ("ESLint", "tool"),
    "sqlalchemy": ("SQLAlchemy", "database"), "prisma": ("Prisma", "database"),
    "psycopg2": ("PostgreSQL", "database"), "pymongo": ("MongoDB", "database"),
    "mongoose": ("MongoDB", "database"), "redis": ("Redis", "database"),
    "boto3": ("AWS SDK", "integration"), "firebase": ("Firebase", "integration"),
    "keyring": ("system keyring", "security"),
}
ROUTE = re.compile(
    r"""(?:@\w+\.(get|post|put|patch|delete|route)|\b(?:app|router)\.(get|post|put|patch|delete))"""
    r"""\(\s*["'](/[^"']*)["']"""
)
METRICS = {
    "accuracy_score|\\baccuracy\\b": "accuracy", "precision_score": "precision",
    "recall_score": "recall", "f1_score": "F1 score", "roc_auc": "ROC AUC",
    "mean_squared_error": "mean squared error", "mean_absolute_error": "mean absolute error",
    "r2_score": "R²", "\\bbleu\\b": "BLEU", "\\brouge\\b": "ROUGE",
}
DATA_FILES = re.compile(r"(^|/)(data|datasets?)/.*\.(csv|tsv|json|jsonl|parquet|npz)$", re.I)
MODEL_FILES = re.compile(r"\.(pt|pth|h5|onnx|pkl|joblib|safetensors|gguf)$", re.I)


@dataclass
class Facts:
    name: str
    description: str = ""
    problem: str = ""
    problem_source: str = ""
    files: list[str] = field(default_factory=list)
    languages: list[tuple[str, int]] = field(default_factory=list)
    technologies: dict[str, list[str]] = field(default_factory=dict)
    """kind -> shown names"""
    commands: list[tuple[str, str]] = field(default_factory=list)
    install: list[str] = field(default_factory=list)
    routes: list[str] = field(default_factory=list)
    modules: list[tuple[str, str]] = field(default_factory=list)
    """(path, first line of its documentation)"""
    environment: list[str] = field(default_factory=list)
    data_files: list[str] = field(default_factory=list)
    model_files: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    workflows: list[str] = field(default_factory=list)
    folders: list[tuple[str, int]] = field(default_factory=list)
    tests: int = 0
    text: str = ""
    """Problem statement, description and README wording, used to judge the category."""


def tracked_files(root: Path) -> list[str]:
    try:
        files = git(["ls-files", "-z"], root).split("\0")
    except (RuntimeError, OSError):
        files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    return [
        f for f in sorted(files)
        if f and not SKIPPED_FOLDERS & set(f.split("/")[:-1])
        and not _matches(f, SECRET_FILES) and (root / f).is_file()
    ][:MAXIMUM_FILES]


def read(root: Path, path: str) -> str:
    try:
        with (root / path).open("rb") as handle:
            data = handle.read(MAXIMUM_BYTES)
    except OSError:
        return ""
    return "" if b"\0" in data[:4096] else data.decode("utf-8", "replace")


def _requirement(line: str) -> str:
    return re.split(r"[\s<>=!~\[;]", line.strip(), maxsplit=1)[0].casefold()


def _manifests(root: Path, facts: Facts) -> set[str]:
    dependencies: set[str] = set()
    for path in facts.files:
        name = path.rsplit("/", 1)[-1]
        if path.count("/") > 2:
            continue
        if name == "package.json":
            try:
                data = json.loads(read(root, path) or "{}")
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            facts.description = facts.description or str(data.get("description", ""))
            for key in ("dependencies", "devDependencies"):
                dependencies |= {d.casefold() for d in data.get(key, {})}
            folder = path.rsplit("/", 1)[0] if "/" in path else ""
            prefix = f"cd {folder} && " if folder else ""
            facts.install.append(f"{prefix}npm install")
            for script, command in list(data.get("scripts", {}).items())[:8]:
                facts.commands.append((f"{prefix}npm run {script}", str(command)[:80]))
        elif name == "pyproject.toml":
            text = read(root, path)
            found = re.search(r'^description\s*=\s*"(.+)"', text, re.M)
            facts.description = facts.description or (found[1] if found else "")
            for block in re.findall(r"dependencies\s*=\s*\[(.*?)\]\s*\n", text, re.S):
                dependencies |= {_requirement(d) for d in re.findall(r'"([^"]+)"', block)}
            optional = re.search(r"\[project\.optional-dependencies\](.*?)(\n\[|\Z)", text, re.S)
            if optional:
                dependencies |= {_requirement(d) for d in re.findall(r'"([^"]+)"', optional[1])}
            extra = '".[dev]"' if optional and re.search(r"^dev\s*=", optional[1], re.M) else "."
            facts.install.append(f"python -m pip install -e {extra}")
            scripts = re.search(r"\[project\.scripts\](.*?)(\n\[|\Z)", text, re.S)
            if scripts:
                for command, target in re.findall(r'^([\w-]+)\s*=\s*"(.+)"', scripts[1], re.M):
                    facts.commands.append((command, f"runs {target}"))
        elif re.fullmatch(r"requirements[\w-]*\.txt", name):
            dependencies |= {
                _requirement(line)
                for line in read(root, path).splitlines()
                if line.strip() and not line.startswith(("#", "-"))
            }
            facts.install.append(f"python -m pip install -r {path}")
        elif name == "go.mod":
            facts.install.append("go mod download")
        elif name == "Cargo.toml":
            facts.install.append("cargo build")
        elif name == "Dockerfile":
            facts.commands.append((f"docker build -f {path} .", "build the container image"))
    return dependencies


def _module_note(path: str, text: str) -> str:
    if path.endswith(".py"):
        found = re.match(r'\s*(?:#[^\n]*\n\s*)*[rRbB]?("""|\'\'\')(.*?)(\1)', text, re.S)
        body = found[2] if found else ""
    else:
        found = re.match(r"\s*/\*\*?(.*?)\*/", text, re.S)
        body = re.sub(r"^\s*\*", "", found[1], flags=re.M) if found else ""
    lines = [line.strip() for line in body.strip().splitlines()]
    return lines[0] if lines else ""


def scan(root: Path) -> Facts:
    root = root.resolve()
    facts = Facts(root.name, files=tracked_files(root))
    dependencies = _manifests(root, facts)
    for dependency in sorted(dependencies):
        if dependency in KNOWN:
            shown, kind = KNOWN[dependency]
            names = facts.technologies.setdefault(kind, [])
            if shown not in names:
                names.append(shown)
    lines: Counter = Counter()
    folders: Counter = Counter()
    imports: set[str] = set()
    environment: set[str] = set()
    metrics: set[str] = set()
    for path in facts.files:
        if "/" in path:
            folders[path.split("/")[0]] += 1
        if DATA_FILES.search(path):
            facts.data_files.append(path)
        if MODEL_FILES.search(path):
            facts.model_files.append(path)
        if path.startswith(".github/workflows/"):
            title = re.search(r"^name:\s*(.+)$", read(root, path), re.M)
            facts.workflows.append(title[1].strip() if title else path.rsplit("/", 1)[-1])
        suffix = Path(path).suffix.lower()
        if suffix not in LANGUAGES or _matches(path, GENERATED_FILES):
            continue
        text = read(root, path)
        lines[LANGUAGES[suffix]] += text.count("\n") + 1
        is_test = bool(re.search(r"(^|/)(tests?|__tests__)/|test_|\.test\.|\.spec\.", path))
        if is_test:
            facts.tests += 1
            continue
        for match in ROUTE.finditer(text):
            method = (match[1] or match[2]).upper()
            facts.routes.append(f"{'ANY' if method == 'ROUTE' else method} {match[3]}")
        environment |= set(
            re.findall(r"""(?:environ(?:\.get)?[\[(]\s*|getenv\()["']([A-Z][A-Z0-9_]{2,})""", text)
        )
        environment |= set(re.findall(r"process\.env\.([A-Z][A-Z0-9_]{2,})", text))
        imports |= {m.casefold() for m in re.findall(r"^\s*(?:from|import)\s+(\w+)", text, re.M)}
        for pattern, shown in METRICS.items():
            if re.search(pattern, text):
                metrics.add(shown)
        note = _module_note(path, text)
        if note and path.count("/") <= 3:
            facts.modules.append((path, redact(note)[:140]))
    # Libraries used but not declared still count.
    for imported in sorted(imports):
        alias = {"sklearn": "scikit-learn"}.get(imported, imported)
        if alias in KNOWN:
            shown, kind = KNOWN[alias]
            names = facts.technologies.setdefault(kind, [])
            if shown not in names:
                names.append(shown)
    facts.languages = lines.most_common(6)
    facts.folders = folders.most_common(10)
    facts.environment = sorted(environment - {"HOME", "PATH", "LOCALAPPDATA", "GITHUB_SHA"})[:15]
    facts.metrics = sorted(metrics) if "model" in facts.technologies else []
    facts.routes = list(dict.fromkeys(facts.routes))[:20]
    for candidate in PROBLEM_FILES:
        if candidate in facts.files:
            facts.problem = redact(read(root, candidate)).strip()[:6000]
            facts.problem_source = candidate
            break
    config = root / ".whackiest.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            facts.name = str(data.get("name") or facts.name)
            facts.description = str(data.get("description") or facts.description)
        except (ValueError, OSError, AttributeError):
            pass
    facts.text = f"{facts.problem}\n{facts.description}"
    return facts
