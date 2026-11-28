import json
from pathlib import Path

from cherry.self_test import run_self_test


def test_runtime_self_test(tmp_path: Path) -> None:
    output_path = tmp_path / "result.json"

    assert run_self_test(output_path) == 0
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["checks"]["provider_model"] == "ollama"
