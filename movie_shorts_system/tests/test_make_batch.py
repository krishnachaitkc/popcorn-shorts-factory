import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_batch as mb  # noqa: E402


def test_a_highlight_inside_quotes_keeps_its_quote_marks():
    """Seen on 09 and 16: the card read '" Not Wings ."' because the quote marks became words of their own."""
    words = mb.rich_tokens('McCartney named the band "Not Wings." on purpose', "Not Wings")
    assert words[4:6] == [('"Not', True), ('Wings."', True)]
    assert mb.rich_tokens('He said "Well I\'m doing it!"', "Well I'm doing it")[-1] == ('it!"', True)
    assert mb.rich_tokens("just play it dead straight.", "play it dead straight")[-1] == ("straight.", True)
    assert mb.rich_tokens("Spielberg's dinosaurs", "Spielberg")[0] == ("Spielberg's", True)


def test_the_series_tab_stays_below_the_phones_clock():
    """The tab sticks up 60 px above the card; it once sat right where a phone shows its clock."""
    strip = mb.CFG["phone_overlay"]["top"][3]
    ty0 = mb.CFG["layout"]["text_card"][1]
    assert mb.card_top(ty0, {"name": "ON SET"}) - mb.TAB_H >= strip
    assert mb.card_top(ty0, None) == ty0


def test_the_uploaded_title_gets_his_mood_emoji_before_the_film(monkeypatch):
    """Memelogyz (Data API, 2026-11-18): 87 of his last 100 titles carry one emoji, 80 right before ' | '.
    Our first copy of his titles lost the emojis to a text-encoding bug, so the rule is checked here."""
    monkeypatch.setitem(mb.CFG, "title_emoji", {"funny": "😂", "sad": "💔", "neutral": "", "default": "😳"})
    t = "Jack Nicholson Made Up 'Here's Johnny' on the SPOT | The Shining (1980)"
    assert mb.title_with_emoji(t, "funny") == "Jack Nicholson Made Up 'Here's Johnny' on the SPOT 😂 | The Shining (1980)"
    assert mb.title_with_emoji(t, "mindblown").endswith("SPOT 😳 | The Shining (1980)")     # not listed: the default
    assert mb.title_with_emoji(t, "neutral") == t                                            # empty: no emoji
    assert mb.title_with_emoji("He Cried for REAL 💔 | Up (2009)", "funny") == "He Cried for REAL 💔 | Up (2009)"
    assert mb.title_with_emoji("An older title with no film part", "sad") == "An older title with no film part 💔"
    assert mb.title_with_emoji("**Bold** hook here | Film (2000)", "funny") == "Bold hook here 😂 | Film (2000)"
    full = "A" * 85 + " | Film (2000)"                     # 99 characters: an emoji would pass YouTube's 100
    assert mb.title_with_emoji(full, "funny") == full


def test_the_upload_queue_carries_the_emoji_title(monkeypatch, tmp_path):
    monkeypatch.setattr(mb, "OUT", tmp_path)
    monkeypatch.setitem(mb.CFG, "title_emoji", {"funny": "😂", "default": "😳"})
    row = {"id": "t1", "movie": "The Shining", "year": "1980", "emotion": "funny", "date": "2026-11-20", "slot": "",
           "title": "Jack Nicholson Made Up 'Here's Johnny' on the SPOT | The Shining (1980)",
           "comment": "the way he just MADE that up", "fact_source_url": "https://a.com/x",
           "fact_source_2": "https://b.com/y", "source_ok": "yes", "disclosure": "no"}
    path = mb.make_queue([row], [{"id": "t1", "emote": "smiling"}])
    import csv
    with path.open(newline="", encoding="utf-8") as f:
        queued = list(csv.DictReader(f))
    assert queued[0]["title"] == "Jack Nicholson Made Up 'Here's Johnny' on the SPOT 😂 | The Shining (1980)"


def test_a_video_avoids_the_reactions_of_the_videos_right_after_it(monkeypatch, tmp_path):
    """Videos are made out of order: on 2026-11-18 four made one at a time all smiled, each checked only
    against the videos before it."""
    import csv
    monkeypatch.setattr(mb, "OUT", tmp_path)
    queue = [{"id": "a", "status": "uploaded", "publish_at_utc": "2026-11-18T22:00:00Z", "emote": "neutral",
              "background": "cool"},
             {"id": "c", "status": "review", "publish_at_utc": "2026-11-19T07:00:00Z", "emote": "smiling",
              "background": "warm"},
             {"id": "d", "status": "review", "publish_at_utc": "2026-11-19T10:00:00Z", "emote": "thumbs_up",
              "background": "deep"}]
    with (tmp_path / "upload_queue.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(queue[0]))
        w.writeheader()
        w.writerows(queue)
    before, walls, after = mb.previous_looks([{"id": "b", "date": "2026-11-18", "slot": "8"}])   # 23:00 ET
    assert before == ["neutral"] and walls == ["cool"] and after == ["smiling", "thumbs_up"]
    funny = {"id": "b", "emotion": "funny", "fact": "", "title": "", "comment": ""}
    available = ["aha", "laughing", "neutral", "smiling", "thumbs_up"]
    assert mb.resolve_emote(funny, available, before, after) == "aha"
    spare = mb.previous_looks([{"id": "s", "date": "2026-11-19", "slot": ""}])       # no slot yet: the latest
    assert spare[0] == ["neutral", "smiling", "thumbs_up"] and spare[2] == []


def test_the_subscribe_button_pops_in_after_the_hook():
    """The owner's call 2026-11-18: no button in the first 3 s, where the viewer decides to stay or swipe."""
    import subscribe_cta as sc
    cta = mb.cta_for_video({"id": "x", "callouts": "", "comment_emoji": "😂"}, 9.0)
    assert cta["intro"] == "pop" and cta["start"] == 3.0 and cta["taps"] and all(t >= 3.9 for t in cta["taps"])
    clip = sc.CTA(cta)
    assert clip.frame(0.1).getbbox() is None and clip.frame(2.9).getbbox() is None
    assert clip.frame(4.0).getbbox()


def test_the_popped_in_button_stays_subscribed_to_the_end():
    """The final look refused 16_captain twice (2026-11-18): after its tap the button turned back into SUBSCRIBE
    and was tapped again, so the channel seemed to unsubscribe itself mid-video. Now: one tap, then it holds."""
    from PIL import ImageChops

    import subscribe_cta as sc
    for duration in (6.0, 9.0, 10.0, 14.0):
        cta = mb.cta_for_video({"id": f"hold{duration}", "callouts": "", "comment_emoji": "😂"}, duration)
        assert len(cta["taps"]) == 1, duration
        assert 0.55 + cta["hold"] >= duration - cta["taps"][0], duration      # it never fades back to SUBSCRIBE
        if duration >= 9:                                                      # the tap's burst is over well before
            clip = sc.CTA(cta)                                                 # the end: the last frames stand still
            settled = clip.frame(cta["taps"][0] + 2.2)
            assert ImageChops.difference(settled, clip.frame(duration - 0.05)).getbbox() is None, duration


def test_a_render_whose_clip_box_is_empty_is_refused(tmp_path):
    """Kiss Kiss Bang Bang's first frame (2026-11-18) showed the bare background where the clip goes."""
    import subprocess
    import make_batch as mb
    x, y, w, h = mb.CFG["layout"]["clip"][:4]
    flat, good = tmp_path / "flat.mp4", tmp_path / "good.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=beige:s=1080x1920:d=1:r=30",
                    "-pix_fmt", "yuv420p", str(flat)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=beige:s=1080x1920:d=1:r=30",
                    "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:d=1:r=30", "-filter_complex",
                    f"[0][1]overlay={x}:{y}", "-pix_fmt", "yuv420p", str(good)], check=True)
    assert "clip box is empty at 0.0 s" in mb.clip_box_flat(flat)
    assert mb.clip_box_flat(good) == ""
