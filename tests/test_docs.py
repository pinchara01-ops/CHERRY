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

    for page in ("docs/mcp-tools.md", "docs/whackiest.md"):
        assert page in readme and (ROOT / page).is_file()


def test_the_packaged_app_includes_the_davinci_script() -> None:
    build = (ROOT / "scripts" / "build.ps1").read_text(encoding="utf-8")

    assert "davinci.lua" in build and (ROOT / "src/cherry/reel/davinci.lua").is_file()


def test_the_readme_holds_both_levels_of_design() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    for heading in ("## Architecture", "### High-level design", "### Low-level design"):
        assert f"\n{heading}\n" in readme
    assert readme.count("```mermaid") >= 8
