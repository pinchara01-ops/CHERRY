"""Decide the wHACKiest prefix for staged changes and describe them."""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from whackiest.changes import FileChange

PREFIXES = {
    "whack": "New features",
    "unbreak": "Bug fixes",
    "polish": "UI/UX improvements",
    "brainwave": "AI/ML implementations",
    "experiment": "Experiments and prototypes",
    "blueprint": "Architecture and refactoring",
    "scribble": "Documentation",
    "tune": "Performance improvements",
    "checkpoint": "Testing and validation",
}
# Tests and notes usually accompany another change, so they only lead on their own.
SUPPORTING = ("scribble", "checkpoint")
MIXED_SHARE = 0.4
LIMIT = 72

DOCS = re.compile(r"(^|/)(docs?|documentation)/|\.(md|mdx|rst|adoc|txt)$|(^|/)LICENSE", re.I)
NOT_DOCS = re.compile(r"(^|/)(requirements[\w-]*|CMakeLists)\.txt$", re.I)
TESTS = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|_test\.\w+$|\.(test|spec)\.\w+$", re.I
)
STYLES = re.compile(r"\.(css|scss|sass|less|svg|png|jpe?g|webp)$", re.I)
UI = re.compile(
    r"(^|/)(ui|components|views|pages|screens|styles|layouts|frontend|site|public)/"
    r"|\.(html|tsx|jsx|vue|svelte|qml)$",
    re.I,
)
EXPERIMENT = re.compile(
    r"(^|/)(experiments?|prototypes?|poc|spikes?|scratch|sandbox|playground)(/|_|-)", re.I
)
ARCHITECTURE = re.compile(
    r"(^|/)(\.github/|Dockerfile|docker-compose|Makefile|terraform|k8s|helm)"
    r"|(^|/)(pyproject\.toml|package\.json|tsconfig\.json|go\.mod|Cargo\.toml|pom\.xml"
    r"|requirements[\w-]*\.txt|setup\.py|\.gitignore|\.editorconfig)$",
    re.I,
)
AI_PATH = re.compile(
    r"(^|/)(models?|training|inference|embeddings?|ml|ai|prompts?|datasets?)/"
    r"|\.ipynb$|(train|infer|predict|embedding)[\w-]*\.py$",
    re.I,
)
AI_CODE = re.compile(
    r"^\s*(from|import)\s+(torch|tensorflow|keras|sklearn|transformers|xgboost|lightgbm"
    r"|openai|anthropic|langchain\w*|llama_index)\b|\.(fit|predict)\(|\bfit_transform\(",
    re.M,
)
PERFORMANCE = re.compile(
    r"\b(lru_cache|functools\.cache|memoi[sz]e\w*|cach(e|ed|ing)|debounce|throttle|lazy"
    r"|batch(ed|ing)?|optimi[sz]\w+|speed ?up|faster|latency|asyncio\.gather|Promise\.all"
    r"|CREATE INDEX|useMemo|useCallback)\b",
    re.I,
)
FIX = re.compile(
    r"\b(fix(es|ed)?|bug|crash|regression|workaround|hotfix|edge case|race condition"
    r"|off[- ]by[- ]one|leak)\b"
    r"|\bexcept\b|\bcatch\s*\(|\bis (not )?None\b|[!=]== ?(null|undefined)|\?\.|\btimeout\b",
    re.I,
)
REFACTOR = re.compile(r"\b(refactor\w*|restructure|decouple|extract(ed)?|rename[ds]?)\b", re.I)
SYMBOL = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:public\s+)?(?:async\s+)?"
    r"(?:def|class|function|func|fn|interface|struct)\s+([A-Za-z_]\w*)",
)
CONSTANT_FUNCTION = re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_]\w*)\s*=\s*(?:async\s*)?\(")
COMMENT = re.compile(r"^\s*(#|//|/\*|\*|<!--)")
NOISE = {"main", "init", "__init__", "index", "app", "utils", "helpers", "test", "src"}


@dataclass
class Suggestion:
    prefix: str
    description: str
    reason: str = ""
    confidence: str = "medium"
    alternatives: list[str] = field(default_factory=list)
    split: dict[str, list[str]] = field(default_factory=dict)
    """For mixed changes: prefix -> files, as separate commits would group them."""
    method: str = "rules"

    @property
    def message(self) -> str:
        return f"{self.prefix}: {self.description}"[:LIMIT].rstrip()


def new_symbols(change: FileChange) -> list[str]:
    def names(lines: Sequence[str]) -> list[str]:
        found = []
        for line in lines:
            match = SYMBOL.match(line) or CONSTANT_FUNCTION.match(line)
            if match:
                found.append(match[1])
        return found

    existed = set(names(change.removed))
    return [name for name in names(change.added) if name not in existed]


def classify_file(change: FileChange) -> tuple[str, str]:
    """(prefix, why) for one file."""

    path = change.path
    text = "\n".join(change.added)
    comments = "\n".join(line for line in change.added if COMMENT.match(line))
    if EXPERIMENT.search(path):
        return "experiment", "it is in an experiment or prototype location"
    if TESTS.search(path):
        return "checkpoint", "it is a test"
    if DOCS.search(path) and not NOT_DOCS.search(path):
        return "scribble", "it is documentation"
    if ARCHITECTURE.search(path):
        return "blueprint", "it configures the build or project structure"
    if change.status == "R" and change.added_count + change.removed_count <= 5:
        return "blueprint", "the file was moved or renamed"
    if change.status == "D":
        return "blueprint", "code was removed"
    if STYLES.search(path):
        return "polish", "it changes styles or artwork"
    if AI_PATH.search(path) or AI_CODE.search(text):
        return "brainwave", "it touches models, prompts or machine-learning code"
    added_symbols = new_symbols(change)
    # Words in a comment are the author saying what the change is for.
    if FIX.search(comments):
        return "unbreak", "a comment says it fixes a problem"
    if PERFORMANCE.search(comments) or (change.status == "M" and PERFORMANCE.search(text)):
        return "tune", "it adds caching, batching or other speed-ups"
    if REFACTOR.search(comments):
        return "blueprint", "a comment says it restructures code"
    if change.status == "A":
        return ("polish" if UI.search(path) and not added_symbols else "whack"), "it is new"
    if added_symbols and change.added_count > change.removed_count * 2:
        return ("whack"), "it adds new functions or classes"
    if UI.search(path):
        return "polish", "it changes the interface"
    if FIX.search(text):
        return "unbreak", "it adds error handling or guards"
    balanced = min(change.added_count, change.removed_count) >= 15
    if balanced and abs(change.added_count - change.removed_count) < change.added_count * 0.4:
        return "blueprint", "much code was rewritten without new features"
    if change.added_count <= 15 and change.removed_count:
        return "unbreak", "a small correction to existing code"
    return "whack", "it extends existing code"


def humanise(name: str) -> str:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").replace("-", " ")
    words = spaced.split()
    if words and words[0].lower() in {"test", "add", "get", "set"} and len(words) > 1:
        words = words[1:]
    return " ".join(w if w.isupper() else w.lower() for w in words)


def stem(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    name = name.split(".")[0] or name
    parts = path.split("/")
    if name.lower() in NOISE and len(parts) > 1:
        name = parts[-2]
    return humanise(re.sub(r"^test_|_test$", "", name)) or name


def subject(changes: Sequence[FileChange]) -> str:
    symbols = [
        humanise(name)
        for change in sorted(changes, key=lambda c: -c.weight)
        for name in new_symbols(change)
        if not name.startswith("_") and name.lower() not in NOISE
    ]
    symbols = list(dict.fromkeys(filter(None, symbols)))
    if 1 <= len(symbols) <= 2:
        return " and ".join(symbols)
    biggest = sorted(changes, key=lambda c: -c.weight)
    if len(biggest) == 1:
        return stem(biggest[0].path)
    folders = Counter(c.path.rsplit("/", 1)[0] for c in biggest if "/" in c.path)
    if folders and folders.most_common(1)[0][1] == len(biggest):
        return humanise(folders.most_common(1)[0][0].rsplit("/", 1)[-1])
    names = list(dict.fromkeys(stem(c.path) for c in biggest))
    return names[0] if len(names) == 1 else f"{names[0]} and {names[1]}"


def describe(prefix: str, changes: Sequence[FileChange]) -> str:
    what = subject(changes)
    statuses = {change.status for change in changes}
    new = statuses == {"A"}
    if statuses == {"D"}:
        return f"remove {what}"
    if statuses == {"R"} and len(changes) == 1:
        return f"move {stem(changes[0].old_path)} to {changes[0].path}"
    templates = {
        "whack": f"add {what}",
        "unbreak": f"resolve {what} issue",
        "polish": f"improve {what} interface",
        "brainwave": f"{'implement' if new else 'update'} {what} model logic",
        "experiment": f"prototype {what}",
        "blueprint": f"{'set up' if new else 'restructure'} {what}",
        "scribble": f"{'add' if new else 'update'} {what} documentation",
        "tune": f"speed up {what}",
        "checkpoint": f"{'add' if new else 'update'} tests for {what}",
    }
    text = re.sub(r"\b(\w+) \1\b", r"\1", templates[prefix])
    return text[: LIMIT - len(prefix) - 2].rstrip()


def suggest(changes: Sequence[FileChange]) -> Suggestion:
    if not changes:
        raise ValueError("Nothing is staged. Use git add first.")
    counted = [c for c in changes if not c.generated] or list(changes)
    groups: dict[str, list[FileChange]] = {}
    reasons: dict[str, str] = {}
    for change in counted:
        prefix, why = classify_file(change)
        groups.setdefault(prefix, []).append(change)
        reasons.setdefault(prefix, f"{change.path}: {why}")
    weights = {prefix: sum(c.weight for c in files) for prefix, files in groups.items()}
    leading = [p for p in weights if p not in SUPPORTING] or list(weights)
    ranked = sorted(leading, key=lambda p: -weights[p])
    prefix = ranked[0]
    rivals = [p for p in ranked[1:] if weights[p] >= weights[prefix] * MIXED_SHARE]
    others = rivals + [p for p in sorted(weights, key=lambda p: -weights[p])
                       if p != prefix and p not in rivals]
    alternatives = [f"{p}: {describe(p, groups[p])}" for p in others[:3]]
    if rivals:
        confidence = "low (mixed changes)"
    elif len(groups) == 1:
        confidence = "high"
    else:
        confidence = "medium"
    split = (
        {p: [c.path for c in groups[p]] for p in [prefix, *rivals]} if rivals else {}
    )
    return Suggestion(
        prefix,
        describe(prefix, groups[prefix]),
        reasons[prefix],
        confidence,
        alternatives,
        split,
    )


VALID = re.compile(rf"^({'|'.join(PREFIXES)}): \S.{{2,}}$")
ALLOWED_AS_IS = re.compile(r"^(Merge |Revert |fixup! |squash! |amend! )")


def is_valid(first_line: str) -> bool:
    return bool(VALID.match(first_line) or ALLOWED_AS_IS.match(first_line))
