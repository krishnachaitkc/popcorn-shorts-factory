# Put the Commentator inside OpenBot (about 2 minutes, once)

1. Open OpenBot and create a new agent:
   - **Name:** `Popcorn Commentator` (exactly this; the system finds the agent by this name)
   - **Model:** Claude Opus 5.5, effort medium (or any model you like; the Commentator switches at once)
   - **Description / instructions:** paste this one line:

     > You are the Popcorn Commentator. Before every answer, read
     > D:\Projects\youtubeTextShortsSystem\movie_shorts_system\ops\openbot\commentator.md and follow it exactly.

   - Notifications: **on**
2. In the agent's settings, turn **Local scripts on**. This lets the system send the agent its tasks.
3. Tell T3 "done". T3 runs `py ai.py set commentator --engine openbot --model claude-opus-5-5 --effort medium`
   and sends one test note.

What happens after that:
- The agent posts the morning brief (06:45), the midday note (13:30), the day wrap (15:00) and the
  Friday digest (16:30) in its OpenBot chat. It also explains every red alert there.
- Ask it anything in that chat ("any updates?", "why was Spy sent back?").
- The same notes also appear in the control room.
- If OpenBot is closed when a note is due, the system writes that note with Claude Code directly,
  so the control room never misses one.
