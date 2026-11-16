import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pipeline as pl  # noqa: E402


@pytest.fixture(autouse=True)
def _alerts_stay_in_the_test(tmp_path, monkeypatch):
    """No test may write to the real ops/alerts.jsonl (the control room and the pop-ups read it)."""
    monkeypatch.setattr(pl, "ALERTS", tmp_path / "_alerts" / "alerts.jsonl")
