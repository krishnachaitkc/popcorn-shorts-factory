import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pipeline as pl  # noqa: E402


@pytest.fixture(autouse=True)
def _alerts_stay_in_the_test(tmp_path, monkeypatch):
    """No test may write to the real ops/alerts.jsonl (the control room and the pop-ups read it)."""
    monkeypatch.setattr(pl, "ALERTS", tmp_path / "_alerts" / "alerts.jsonl")


@pytest.fixture(autouse=True)
def _sources_read_fine(monkeypatch):
    """No test reaches the web to read a card's sources at writing time, unless it fakes the reader itself."""
    import ai
    monkeypatch.setattr(ai, "unreadable_sources", lambda fields: [])


@pytest.fixture(autouse=True)
def _no_hearing(monkeypatch):
    """No test loads the speech model or downloads sound: hearing reports "not measured" unless a test fakes it."""
    import audio_check
    monkeypatch.setattr(audio_check, "_whisper", lambda name: None)
    monkeypatch.setattr(audio_check, "download_audio", lambda vid, folder: None)


@pytest.fixture(autouse=True)
def _old_order_unless_asked(monkeypatch):
    """Cards made in a test are new, so clips first would apply to all of them: tests keep the old order unless they
    are about clips first and set config clips_first_from themselves."""
    monkeypatch.setitem(pl.CFG, "clips_first_from", "")


@pytest.fixture(autouse=True)
def _no_real_lead_pool(tmp_path, monkeypatch):
    """No test plans from the real research/lead_pool.csv (the conductor refills free slots every round): a test that
    plans gives its own pool."""
    import planner
    monkeypatch.setattr(planner, "POOL", tmp_path / "_no_pool" / "lead_pool.csv")
