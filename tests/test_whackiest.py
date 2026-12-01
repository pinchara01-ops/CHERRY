import json
import subprocess
from pathlib import Path

import pytest

from whackiest import hooks, model, readme
from whackiest.changes import redact, staged_changes
from whackiest.classify import PREFIXES, is_valid, suggest
from whackiest.scan import scan


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, encoding="utf-8",
        check=True,
    ).stdout


def write(root: Path, path: str, text: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "WHACK_AI"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "a repo"  # the space is deliberate
    root.mkdir()
    git(root, "init", "-q")
    for key, value in (("user.name", "Tester"), ("user.email", "t@example.org"),
                       ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
        git(root, "config", key, value)
    return root


def stage(root: Path, files: dict[str, str]):
    for path, text in files.items():
        write(root, path, text)
    git(root, "add", "-A")
    return suggest(staged_changes(root))


# --- classification ---


@pytest.mark.parametrize(
    ("path", "text", "prefix"),
    [
        ("auth/google.py", "def google_login(user):\n    return user\n", "whack"),
        ("README.md", "# Installation guide\n", "scribble"),
        ("tests/test_login.py", "def test_login():\n    assert True\n", "checkpoint"),
        ("styles/dashboard.css", ".card { margin: 4px; }\n", "polish"),
        ("pipeline/predict.py", "from sklearn.linear_model import Ridge\n", "brainwave"),
        ("experiments/idea.py", "def try_it():\n    pass\n", "experiment"),
        ("pyproject.toml", "[project]\nname = 'x'\n", "blueprint"),
    ],
)
def test_new_files_get_the_right_prefix(repo, path, text, prefix) -> None:
    result = stage(repo, {path: text})

    assert result.prefix == prefix and result.prefix in PREFIXES
    assert is_valid(result.message) and len(result.message) <= 72


def committed(root: Path, files: dict[str, str]) -> None:
    stage(root, files)
    git(root, "commit", "-qm", "whack: start", "--no-verify")


def test_edits_are_read_for_what_they_do(repo) -> None:
    committed(repo, {"api/client.py": "def fetch(url):\n    return get(url)\n",
                     "core/search.py": "def search(q):\n    return scan(q)\n"})

    fixed = stage(
        repo,
        {"api/client.py": "def fetch(url):\n    # fix the timeout crash\n"
                          "    return get(url, timeout=5)\n"},
    )
    assert fixed.message == "unbreak: resolve client issue"

    git(repo, "commit", "-qm", "unbreak: x y z", "--no-verify")
    faster = stage(
        repo,
        {"core/search.py": "from functools import lru_cache\n\n@lru_cache\n"
                           "def search(q):\n    return scan(q)\n"},
    )
    assert faster.prefix == "tune"


def test_moves_and_deletions_are_architecture(repo) -> None:
    committed(repo, {"old/name.py": "VALUE = 1\n" * 5})
    (repo / "new").mkdir()
    git(repo, "mv", "old/name.py", "new/name.py")

    moved = suggest(staged_changes(repo))

    assert moved.prefix == "blueprint" and moved.description.startswith("move")


def test_tests_that_accompany_a_feature_do_not_make_it_mixed(repo) -> None:
    result = stage(
        repo,
        {"app/login.py": "def google_login():\n    return 1\n",
         "tests/test_login.py": "def test_google_login():\n    assert 1\n" * 20},
    )

    assert result.message == "whack: add google login" and not result.split


def test_mixed_changes_offer_a_split(repo) -> None:
    result = stage(
        repo,
        {"app/export.py": "def export_report():\n    return 1\n" * 3,
         "styles/main.css": ".a { color: red; }\n" * 6},
    )

    assert "mixed" in result.confidence and len(result.split) == 2
    assert result.alternatives and all(is_valid(a) for a in result.alternatives)


def test_secrets_never_leave_the_machine(repo) -> None:
    stage(repo, {".env": "OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwx\n",
                 "config.py": 'API_KEY = "hunter2hunter2"\n'})

    prompt = model.diff_prompt(staged_changes(repo))

    assert "abcdefgh" not in prompt and "hunter2" not in prompt and ".env" in prompt
    assert redact("ghp_" + "a" * 30) == "[redacted]"
    with pytest.raises(ValueError):
        suggest([])


def test_a_model_answer_is_used_only_when_it_follows_the_convention(repo, monkeypatch) -> None:
    stage(repo, {"app/x.py": "def thing():\n    pass\n"})
    monkeypatch.setenv("WHACK_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    answers = iter(
        ['{"message": "brainwave: implement prediction pipeline", "reason": "model code"}',
         '{"message": "feat: nope"}']
    )
    monkeypatch.setattr(model, "complete", lambda *_a, **_k: next(answers))

    good = hooks.make_suggestion(repo, lambda _m: None)
    bad = hooks.make_suggestion(repo, lambda _m: None)

    assert (good.method, good.message) == (
        "model", "brainwave: implement prediction pipeline")
    assert bad.method == "rules" and is_valid(bad.message)


def test_without_opting_in_no_model_is_called(repo, monkeypatch) -> None:
    stage(repo, {"app/x.py": "def thing():\n    pass\n"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(model, "complete", lambda *_a: pytest.fail("code was sent"))

    assert hooks.make_suggestion(repo).method == "rules"


# --- hooks in a real repository ---


def test_installed_hooks_suggest_enforce_and_commit(repo, monkeypatch) -> None:
    monkeypatch.setenv("GIT_EDITOR", "true")  # the developer saves without editing
    hooks.install(repo)
    write(repo, "auth/google.py", "def google_login():\n    return 1\n")
    git(repo, "add", "-A")

    git(repo, "commit", "-q")

    assert git(repo, "log", "-1", "--format=%B").strip() == "whack: add google login"

    write(repo, "auth/google.py", "def google_login():\n    return 2\n")
    git(repo, "add", "-A")
    with pytest.raises(subprocess.CalledProcessError) as refused:
        git(repo, "commit", "-qm", "fixed stuff")
    assert "does not follow" in refused.value.stderr
    git(repo, "commit", "-qm", "unbreak: return the right value")
    assert hooks.uninstall(repo) == list(hooks.HOOKS)


def test_other_hooks_are_kept(repo) -> None:
    folder = hooks.hooks_folder(repo)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "commit-msg").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    with pytest.raises(RuntimeError):
        hooks.install(repo)
    hooks.install(repo, force=True)
    hooks.uninstall(repo)

    assert "exit 0" in (folder / "commit-msg").read_text(encoding="utf-8")


def test_the_developer_can_edit_or_cancel(repo) -> None:
    stage(repo, {"app/x.py": "def thing():\n    pass\n"})
    made: list[str] = []
    answers = iter(["e", "nonsense", "e", "tune: speed up thing"])

    hooks.review(repo, lambda _p: next(answers), lambda _t: None,
                 lambda m: made.append(m) or 0)
    cancelled = hooks.review(repo, lambda _p: "q", lambda _t: None, lambda _m: 0)

    assert made == ["tune: speed up thing"] and cancelled == 1


# --- personalised README ---

PROJECTS = {
    "ai_ml": (
        {"requirements.txt": "torch\nscikit-learn\npandas\n",
         "PROBLEM_STATEMENT.md": "# Problem\n\nPredict crop disease from leaf images.\n",
         "src/train.py": '"""Train the classifier."""\nfrom sklearn.metrics import f1_score\n',
         "data/leaves.csv": "a,b\n"},
        ["Models", "Datasets", "Evaluation metrics"],
    ),
    "fintech": (
        {"requirements.txt": "fastapi\nrazorpay\n",
         "PROBLEM_STATEMENT.md": "Help shops reconcile UPI payment transactions.\n",
         "app/payments.py": '"""Take payments and verify signatures."""\nimport os\n'
                            'KEY = os.environ["RAZORPAY_SECRET"]\n'
                            '@app.post("/pay")\ndef pay():\n    pass\n'},
        ["Financial use case", "Transaction workflows", "Security considerations"],
    ),
    "web_app": (
        {"package.json": json.dumps({"description": "A web app to plan trips in the browser",
                                     "dependencies": {"react": "1", "express": "1"},
                                     "scripts": {"dev": "vite"}}),
         "src/server.js": "/** Serves the planner. */\napp.get('/trips', list)\n"},
        ["Features", "Architecture", "Installation", "Usage"],
    ),
    "developer_tool": (
        {"pyproject.toml": '[project]\nname = "lintit"\ndescription = "A command-line linter '
                           'for developers"\ndependencies = [\n  "typer",\n]\n'
                           '[project.scripts]\nlintit = "lintit.cli:main"\n',
         ".github/workflows/ci.yml": "name: CI\n"},
        ["Installation", "Commands", "Integrations"],
    ),
}


@pytest.mark.parametrize("kind", list(PROJECTS))
def test_each_kind_of_project_gets_its_own_sections(repo, kind) -> None:
    files, sections = PROJECTS[kind]
    stage(repo, files)

    _current, wanted = readme.build(repo, report=lambda _m: None)

    assert readme.categorise(scan(repo))[0] == kind
    for name in sections:
        assert f"## {name}" in wanted, name
    other = {"ai_ml": "Transaction workflows", "fintech": "Evaluation metrics",
             "web_app": "Models", "developer_tool": "Financial use case"}[kind]
    assert f"## {other}" not in wanted


def test_existing_writing_is_kept_and_reruns_change_nothing(repo) -> None:
    files, _sections = PROJECTS["web_app"]
    own = "# Trips\n\nHand written.\n\n## Installation\n\nAsk Asha.\n"
    stage(repo, {**files, "README.md": own})

    _current, first = readme.build(repo, report=lambda _m: None)
    write(repo, "README.md", first)
    _current, second = readme.build(repo, report=lambda _m: None)

    assert first.startswith(own.rstrip()) and first.count("## Installation") == 1
    assert first == second and first.count(readme.START) == 1
    write(repo, "README.md", first + "\nA footer of my own.\n")
    assert readme.build(repo, report=lambda _m: None)[1].endswith("A footer of my own.\n")


def test_damaged_markers_are_left_alone(repo) -> None:
    stage(repo, {"README.md": f"# X\n{readme.START}\n"})

    with pytest.raises(ValueError):
        readme.build(repo, report=lambda _m: None)


def test_a_model_may_rephrase_but_not_add_headings(repo, monkeypatch) -> None:
    files, _sections = PROJECTS["developer_tool"]
    stage(repo, files)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    reply = {"sections": {"Overview": "A sharper overview.", "Commands": "## Hijack\ntext"}}
    monkeypatch.setattr(model, "complete", lambda *_a, **_k: json.dumps(reply))

    _current, wanted = readme.build(repo, use_model=True, report=lambda _m: None)

    assert "A sharper overview." in wanted and "Hijack" not in wanted
    assert "`lintit`" in wanted
