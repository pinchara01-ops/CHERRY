"""The checks a push must pass before the website goes live."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PAGE = (SITE / "index.html").read_text(encoding="utf-8")


def stamper():
    spec = importlib.util.spec_from_file_location("stamp_site", ROOT / "scripts" / "stamp_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_local_picture_exists() -> None:
    sources = re.findall(r'src="(?!https?:|data:)([^"]+)"', PAGE)

    assert sources and all((SITE / source).is_file() for source in sources)


def test_every_in_page_link_has_a_target() -> None:
    targets = set(re.findall(r'id="([^"]+)"', PAGE))
    wanted = set(re.findall(r'href="#([^"]+)"', PAGE))
    wanted |= set(re.findall(r'aria-controls="([^"]+)"', PAGE))

    assert wanted - targets == set()


def test_downloads_point_at_one_release() -> None:
    versions = set(re.findall(r"releases/(?:download|tag)/v([0-9.]+)", PAGE))

    assert len(versions) == 1


def test_the_deployed_page_names_its_commit(tmp_path) -> None:
    commit = "abcdef1234567890abcdef1234567890abcdef12"

    stamper().stamp(tmp_path, commit)

    assert "Build abcdef1" in (tmp_path / "index.html").read_text(encoding="utf-8")
    assert json.loads((tmp_path / "version.json").read_text())["commit"] == commit
    with pytest.raises(ValueError):
        stamper().stamp(tmp_path, "not a commit; rm -rf /")
