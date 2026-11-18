import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lead_pool as lp  # noqa: E402

CFG = {"bonus": 25, "names": ["Spider-Man", "Avengers", "Furious", "Thor"]}


def test_a_big_film_gets_the_owners_lean_and_an_older_one_does_not():
    """The owner's call 2026-11-19: picks lean toward films people already want."""
    assert lp.big_bonus("Spider-Man: No Way Home (2021)", cfg=CFG) == 25
    assert lp.big_bonus("Avengers: Endgame", cfg=CFG) == 25
    assert lp.big_bonus("The Goonies", cfg=CFG) == 0
    assert lp.big_bonus("Thoroughbreds", cfg=CFG) == 0              # whole words only


def test_a_lead_with_no_film_is_matched_on_its_idea_but_not_on_everyday_words():
    assert lp.big_bonus("", "Why Spider-Man Always Loses His First Fight", cfg=CFG) == 25
    assert lp.big_bonus("", "The director was furious when the actor walked off", cfg=CFG) == 0
    assert lp.big_bonus("Fast & Furious 6", cfg=CFG) == 25           # a film name may still say Furious
