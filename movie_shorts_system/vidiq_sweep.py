# -*- coding: utf-8 -*-
"""vidIQ sweep: breakouts on channels we don't watch yet, and similar channels, paced by the credits.

    py vidiq_sweep.py plan            # what is due and why (no calls)
    py vidiq_sweep.py balance         # read the credit balance (a free vidIQ call)
    py vidiq_sweep.py run             # do whatever is due: a breakout sweep and/or a similar-channels pass
    py vidiq_sweep.py run --dry-run   # show the requests without spending anything

vidIQ is a claude.ai connector, so the script reaches it through headless Claude Code (`claude -p`, with
only the vidIQ tools allowed and a fixed answer format). Nothing in the daily run depends on it.

  * Breakout sweep: vidIQ outliers (Shorts, English, this month) for each keyword in config vidiq.keywords,
    plus one "fastest now" trending check. The answer also carries the balance, so the pacing always has
    fresh numbers. Results go to research/vidiq_leads.csv, which lead_pool.py ranks with the other sources.
  * Similar channels: vidIQ's competitor search for each watched channel. The candidates go to
    research/scout/vidiq_candidates.json; channel_scout.py judges them for free like its own finds.

Pacing (the credits are spread evenly to the renewal date, so it never runs dry mid-month): with C credits
left and D days to renewal, and the similar pass reserved if it is due before renewal, the sweep can run
S = C // sweep_cost more times, so it runs every ceil(D / S) days (at least daily). On the Free plan that is
about weekly; on Boost about daily. Under one sweep's cost nothing runs.
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

VIDIQ = ROOT / "research" / "vidiq"
LEADS = ROOT / "research" / "vidiq_leads.csv"
CANDIDATES = ROOT / "research" / "scout" / "vidiq_candidates.json"
TOOL = "mcp__claude_ai_vidIQ__"
LEAD_FIELDS = ["url", "title", "film", "channel", "channel_id", "views", "x_median", "age_days", "published", "kinds"]


def cfg():
    v = pl.CFG.get("vidiq", {})
    return {"keywords": v.get("keywords") or ["movie facts"], "sweep_cost": int(v.get("sweep_cost", 20)),
            "similar_cost_each": int(v.get("similar_cost_each", 5)),
            "similar_every_days": int(v.get("similar_every_days", 30)),
            "model": v.get("model", "claude-opus-5-5"), "effort": v.get("effort", "low"),
            "per_keyword": int(v.get("per_keyword", 20)), "timeout": int(v.get("timeout_seconds", 600))}


# ---------------------------------------------------------------- state

def load_state():
    try:
        data = json.loads((VIDIQ / "state.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    VIDIQ.mkdir(parents=True, exist_ok=True)
    pl._write_atomic(VIDIQ / "state.json", (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _day(value):
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------- pacing (pure, tested)

def pacing(balance, state, today, rules, competitors):
    """What may run today: {"sweep": bool, "similar": bool, "interval_days", "reason"}."""
    out = {"sweep": False, "similar": False, "interval_days": None, "reason": ""}
    if not isinstance(balance, dict) or balance.get("totalCredits") is None:
        out["reason"] = "no balance yet: run `py vidiq_sweep.py balance` (free) first"
        return out
    credits = int(balance.get("totalCredits") or 0)
    resets = _day(balance.get("renewableResetsAt")) or (today + timedelta(days=30))
    days_left = max(1, (resets - today).days + 1)
    similar_cost = rules["similar_cost_each"] * max(1, len(competitors))
    last_similar = _day(state.get("last_similar"))
    similar_due = last_similar is None or (today - last_similar).days >= rules["similar_every_days"]
    if similar_due and credits >= similar_cost:
        out["similar"] = True
        credits -= similar_cost
    sweeps = credits // rules["sweep_cost"] if rules["sweep_cost"] > 0 else 0
    if sweeps < 1:
        out["reason"] = (f"{credits} credit(s) left after reserves; a sweep costs {rules['sweep_cost']}: "
                         f"waiting for the renewal on {resets.isoformat()}")
        return out
    interval = max(1, math.ceil(days_left / sweeps))
    out["interval_days"] = interval
    last = _day(state.get("last_sweep"))
    since = (today - last).days if last else None
    if since is None or since >= interval:
        out["sweep"] = True
        out["reason"] = (f"{credits} credits for {sweeps} sweep(s) over {days_left} day(s): one every "
                         f"{interval} day(s); " + ("first sweep" if since is None else f"last one {since} day(s) ago"))
    else:
        out["reason"] = f"next sweep in {interval - since} day(s) (one every {interval} day(s), last {since} ago)"
    return out


# ---------------------------------------------------------------- Claude Code with only vidIQ's tools

def claude_exe():
    """The real Claude Code program (not the npm .cmd wrapper, so arguments pass without a shell)."""
    import shutil
    exe = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(exe) if exe.exists() else (shutil.which("claude.exe") or shutil.which("claude") or "claude")


def run_claude(prompt, schema, tools, rules):
    """One headless Claude Code call; returns its structured answer (a dict)."""
    cmd = [claude_exe(), "-p", prompt, "--model", rules["model"], "--effort", rules["effort"],
           "--output-format", "json", "--json-schema", json.dumps(schema),
           "--allowedTools", " ".join(TOOL + t for t in tools)]
    run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=rules["timeout"], cwd=str(ROOT),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        data = json.loads(run.stdout)
    except ValueError:
        raise pl.CardError(f"Claude Code gave no JSON answer (exit {run.returncode}): {(run.stderr or run.stdout)[-300:]}")
    if data.get("is_error") or not isinstance(data.get("structured_output"), dict):
        raise pl.CardError(f"Claude Code could not finish the vidIQ request: {str(data.get('result'))[:300]}")
    return data["structured_output"], float(data.get("total_cost_usd") or 0)


BALANCE_SCHEMA = {"type": "object", "properties": {
    "totalCredits": {"type": "number"}, "renewableCredits": {"type": "number"},
    "addOnCredits": {"type": "number"}, "renewableResetsAt": {"type": "string"}},
    "required": ["totalCredits", "renewableResetsAt"]}

SWEEP_SCHEMA = {"type": "object", "properties": {
    "balance": BALANCE_SCHEMA,
    "videos": {"type": "array", "items": {"type": "object", "properties": {
        "video_id": {"type": "string"}, "title": {"type": "string"}, "channel": {"type": "string"},
        "channel_id": {"type": "string"}, "views": {"type": "number"},
        "breakout_score": {"type": "number"}, "published_at": {"type": "string"}},
        "required": ["video_id", "title", "views"]}}},
    "required": ["balance", "videos"]}

SIMILAR_SCHEMA = {"type": "object", "properties": {
    "balance": BALANCE_SCHEMA,
    "channels": {"type": "array", "items": {"type": "object", "properties": {
        "channel_id": {"type": "string"}, "handle": {"type": "string"}, "title": {"type": "string"},
        "subscribers": {"type": "number"}, "similar_to": {"type": "string"}},
        "required": ["channel_id"]}}},
    "required": ["balance", "channels"]}


def sweep_prompt(rules):
    kws = "; ".join(f'"{k}"' for k in rules["keywords"])
    return (f"Use only the vidIQ tools. 1) Call vidiq_balance. 2) For each of these keywords call vidiq_outliers "
            f"with contentType \"short\", language \"en\", publishedWithin \"thisMonth\", limit {rules['per_keyword']}: "
            f"{kws}. 3) Call vidiq_trending_videos once with videoFormat \"short\", titleQuery \"movie\", "
            f"sortBy \"recentVph\", videoTitleLanguage \"en\", limit 20. Return every video found (deduplicated "
            f"by video id) with its breakout score (views against its channel's typical video; null for the "
            f"trending ones), views, title, channel name and id, and publish time. Do not call anything else. "
            f"Answer only in the required format.")


def similar_prompt(channel_ids):
    ids = ", ".join(channel_ids)
    return (f"Use only the vidIQ tools. 1) Call vidiq_balance. 2) For each of these YouTube channel ids call "
            f"vidiq_similar_channels with channelId set to it and size 15: {ids}. Return every channel found "
            f"(deduplicated) with its channel id, @handle if known, title, subscriber count and which of the given "
            f"ids it is similar to. Do not call anything else. Answer only in the required format.")


def channel_id(handle):
    """A watched channel's UC id from its @handle, free through yt-dlp."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(["yt-dlp", "--no-warnings", "--flat-playlist", "--playlist-items", "1", "--print",
                          "%(playlist_channel_id)s", f"https://www.youtube.com/@{handle}/shorts"], env=env,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    first = (run.stdout.strip().splitlines() or [""])[0]
    return first if first.startswith("UC") else ""


# ---------------------------------------------------------------- results into the idea pool

def lead_rows(videos, today):
    import hit_miner
    rows = []
    for v in videos:
        vid = str(v.get("video_id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            continue
        pub = _day(v.get("published_at"))
        rows.append({"url": f"https://www.youtube.com/shorts/{vid}", "title": v.get("title", ""),
                     "film": hit_miner.film_of(v.get("title", "")), "channel": v.get("channel", ""),
                     "channel_id": v.get("channel_id", ""), "views": int(v.get("views") or 0),
                     "x_median": v.get("breakout_score") if v.get("breakout_score") is not None else "",
                     "age_days": (today - pub).days if pub else "", "published": pub.isoformat() if pub else "",
                     "kinds": "; ".join(hit_miner.kinds_of(v.get("title", "")))})
    return rows


def write_leads(rows):
    LEADS.parent.mkdir(parents=True, exist_ok=True)
    with LEADS.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LEAD_FIELDS)
        w.writeheader()
        w.writerows(rows)


def write_candidates(channels, today):
    CANDIDATES.parent.mkdir(parents=True, exist_ok=True)
    data = {"found_at": today.isoformat(), "channels": [c for c in channels if str(c.get("channel_id", "")).startswith("UC")]}
    CANDIDATES.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- commands

def balance(rules=None, call=None):
    rules = rules or cfg()
    answer, cost = (call or run_claude)("Use only the vidIQ tools. Call vidiq_balance once and answer with its "
                                        "numbers only.", BALANCE_SCHEMA, ["vidiq_balance"], rules)
    state = load_state()
    state["balance"], state["balance_at"] = answer, pl.now()
    save_state(state)
    return answer, cost


def run(today=None, dry_run=False, force=False, call=None, resolve=None):
    rules, today = cfg(), today or pl.us_today()
    state = load_state()
    competitors = list(pl.CFG.get("competitors", {}).get("movie_facts", []))
    plan_ = pacing(state.get("balance"), state, today, rules, competitors)
    if force:
        plan_["sweep"] = True
    out = {"plan": plan_, "leads": 0, "candidates": 0, "cost_usd": 0.0, "dry_run": dry_run}
    if dry_run:
        out["requests"] = ([sweep_prompt(rules)] if plan_["sweep"] else []) + \
                          ([f"similar channels for {', '.join(competitors)}"] if plan_["similar"] else [])
        return out
    call = call or run_claude
    if plan_["sweep"]:
        answer, cost = call(sweep_prompt(rules), SWEEP_SCHEMA,
                            ["vidiq_balance", "vidiq_outliers", "vidiq_trending_videos"], rules)
        rows = lead_rows(answer.get("videos") or [], today)
        write_leads(rows)
        state["balance"], state["balance_at"] = answer.get("balance"), pl.now()
        state["last_sweep"] = today.isoformat()
        out["leads"], out["cost_usd"] = len(rows), out["cost_usd"] + cost
    if plan_["similar"]:
        ids = [i for i in ((resolve or channel_id)(h) for h in competitors) if i]
        if ids:
            answer, cost = call(similar_prompt(ids), SIMILAR_SCHEMA, ["vidiq_balance", "vidiq_similar_channels"], rules)
            chans = answer.get("channels") or []
            write_candidates(chans, today)
            state["balance"], state["balance_at"] = answer.get("balance"), pl.now()
            state["last_similar"] = today.isoformat()
            out["candidates"], out["cost_usd"] = len(chans), out["cost_usd"] + cost
    save_state(state)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    sub.add_parser("balance")
    p = sub.add_parser("run")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="sweep now even if the pacing says wait")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "balance":
            b, cost = balance()
            print(f"vidIQ credits: {b.get('totalCredits')} (renewable {b.get('renewableCredits')}, bonus "
                  f"{b.get('addOnCredits')}), renews {str(b.get('renewableResetsAt'))[:10]}  (Claude usage ${cost:.2f})")
        elif args.cmd == "plan":
            state = load_state()
            p = pacing(state.get("balance"), state, pl.us_today(), cfg(),
                       pl.CFG.get("competitors", {}).get("movie_facts", []))
            print(f"sweep today: {'yes' if p['sweep'] else 'no'} | similar channels: {'yes' if p['similar'] else 'no'}")
            print(f"  {p['reason']}")
        else:
            r = run(dry_run=args.dry_run, force=args.force)
            print(f"sweep: {'yes' if r['plan']['sweep'] else 'no'} | similar: {'yes' if r['plan']['similar'] else 'no'} "
                  f"| {r['plan']['reason']}")
            if args.dry_run:
                for req in r["requests"]:
                    print(f"  would ask: {req[:160]}")
            else:
                print(f"  {r['leads']} breakout lead(s), {r['candidates']} similar channel(s); "
                      f"Claude usage ${r['cost_usd']:.2f}")
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
