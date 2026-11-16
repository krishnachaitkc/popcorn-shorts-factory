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
