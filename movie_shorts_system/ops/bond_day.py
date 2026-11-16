# -*- coding: utf-8 -*-
"""Bond day (2026-11-17, the owner's launch call): Robert Pattinson was named the 7th James Bond on
2026-11-16. Eight trend cards for the US day of 2026-11-17: four on Pattinson, four on Bond itself.

    py ops/bond_day.py plan      # make the 8 cards (once) and move the day's other cards to 2026-11-19
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

DAY = "2026-11-17"
NEWS = "https://deadline.com/2026/11/robert-pattinson-james-bond-role-amazon-mgm-studios-1237225184/"
WHY = ("Robert Pattinson was named the 7th James Bond on 2026-11-16 (Deadline, NPR, NBC): the biggest movie "
       "story of the week, every feed is talking about it.")
PICKS = [  # (slot, movie, year, the angle for the Maker)
    (3, "The Batman", "2022", "the new James Bond: a true, surprising fact about how Pattinson made The Batman "
     "(for example his Batsuit screen test or how he built the role), tied to the Bond news in the take"),
    (5, "Tenet", "2020", "the new James Bond already played a spy-world agent in Tenet: a true, surprising "
     "on-set fact about Pattinson in Tenet (stunts, the bungee or the scenes he shot), tied to the Bond news"),
    (7, "Twilight", "2008", "the new James Bond was nearly fired from Twilight, or another true, surprising "
     "Pattinson-on-Twilight fact; tied to the Bond news in the take"),
    (8, "Harry Potter and the Goblet of Fire", "2005", "the new James Bond's first big role, Cedric Diggory: a "
     "true, surprising fact about Pattinson's casting or a scene (for example the maze or the graveyard)"),
    (1, "Goldfinger", "1964", "a true, surprising behind-the-scenes fact from the most famous Bond film (the "
     "laser table scene, Oddjob's hat, or the gold paint), with the new-Bond news as the hook"),
    (2, "Casino Royale", "2006", "a true, surprising fact about how Daniel Craig, the Bond Pattinson replaces, "
     "made Casino Royale (an injury in the fights, the parkour opening, or the torture scene)"),
    (4, "Skyfall", "2012", "a true, surprising behind-the-scenes fact from Skyfall (the train fight, the Komodo "
     "dragons, the Aston Martin), with the new-Bond news as the hook"),
    (6, "Dr. No", "1962", "a true, surprising fact about how Sean Connery, the first Bond, was cast or made "
     "Dr. No (the first 007 entrance), as the first of the seven Bonds"),
]


def plan():
    with pl.lock():
        for card in pl.all_cards():
            if card["content"].get("date") == DAY and not card["content"].get("movie", "").startswith("_") and \
                    "bond day" not in (card.get("backing") or {}).get("note", ""):
                pl.edit(card, {"date": "2026-11-19"}, "planner", note="2026-11-17 is Bond day (the owner's call)")
                pl.save(card)
                print("moved", card["id"])
        have = {c["content"]["movie"] for c in pl.all_cards() if c["content"].get("date") == DAY}
        for slot, movie, year, idea in PICKS:
            if movie in have:
                continue
            card = pl.new(movie, "trend", {"kind": "trend", "ref": NEWS, "note": f"bond day: {WHY}", "idea": idea,
                                           "rising": True}, "planner", year=year, date=DAY, slot=str(slot),
                          note="Bond day: Pattinson named the 7th James Bond")
            print("made", card["id"], slot, movie)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["plan"]:
        plan()
