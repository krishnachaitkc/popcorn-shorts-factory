# -*- coding: utf-8 -*-
"""clip_transform's download: a failed download is tried again, and a recut reuses the upload's download."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clip_transform as ct  # noqa: E402

URL = "https://www.youtube.com/watch?v=Fg-FXVnp5KY"


@pytest.fixture
def dl(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "TMP", tmp_path / "dl")
    monkeypatch.setattr(ct.time, "sleep", lambda s: None)
    return tmp_path / "dl"


def test_the_id_is_read_from_any_youtube_link():
    assert ct.video_id(URL) == "Fg-FXVnp5KY"
    assert ct.video_id("https://youtu.be/Fg-FXVnp5KY?t=3") == "Fg-FXVnp5KY"
    assert ct.video_id("https://youtube.com/shorts/Fg-FXVnp5KY") == "Fg-FXVnp5KY"
    assert ct.video_id("https://example.com/a.mp4") == ""


def test_a_failed_download_is_tried_again_and_a_recut_reuses_it(dl, monkeypatch):
    """2026-11-18: one failed yt-dlp download cost 13_kiss and 30_iron a clip-pick try each; it worked again a
    minute later."""
    calls = []

    def fake_run(cmd):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(1, cmd)               # fails once, then works
        (dl / "Fg-FXVnp5KY.mp4").write_bytes(b"video")
    monkeypatch.setattr(ct, "run", fake_run)
    assert ct.download(URL).name == "Fg-FXVnp5KY.mp4" and len(calls) == 2
    assert ct.download(URL).name == "Fg-FXVnp5KY.mp4" and len(calls) == 2     # the recut downloads nothing


def test_a_download_that_keeps_failing_still_fails(dl, monkeypatch):
    calls = []

    def fake_run(cmd):
        calls.append(cmd)
        raise subprocess.CalledProcessError(1, cmd)
    monkeypatch.setattr(ct, "run", fake_run)
    with pytest.raises(subprocess.CalledProcessError):
        ct.download(URL)
    assert len(calls) == ct.TRIES


def test_old_downloads_are_tidied(dl):
    dl.mkdir()
    now = time.time()
    for i in range(ct.KEEP_FILES + 3):
        p = dl / f"v{i:02d}.mp4"
        p.write_bytes(b"x")
        os.utime(p, (now - i * 60, now - i * 60))
    stale = dl / "old.mp4"
    stale.write_bytes(b"x")
    os.utime(stale, (now - (ct.KEEP_HOURS + 1) * 3600,) * 2)
    ct._tidy(now)
    left = sorted(p.name for p in dl.iterdir())
    assert len(left) == ct.KEEP_FILES and "old.mp4" not in left and "v00.mp4" in left
