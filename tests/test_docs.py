import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def exporter():
    spec = importlib.util.spec_from_file_location(
        "export_tool_docs", ROOT / "scripts" / "export_tool_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_tool_catalogue_matches_the_code() -> None:
    written = (ROOT / "docs" / "mcp-tools.md").read_text(encoding="utf-8")

    assert written == exporter().render(), "Run: python scripts/export_tool_docs.py"


def test_every_documented_page_link_exists() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    for page in ("docs/architecture.md", "docs/mcp-tools.md"):
        assert page in readme and (ROOT / page).is_file()
