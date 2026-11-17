# Running Popcorn Buddies on a VPS

The system is Windows-native. The least risky move is a **Windows Server VPS**.
A Linux VPS can work, but several parts must be ported first (see the end).

Goal: the VPS runs the scheduler, AI roles, renderer and uploader; your PC can be off.

---

## 1. Pick the VPS

| Item | Minimum | Comfortable |
|---|---|---|
| OS | Windows Server 2022 | Windows Server 2022/2025 |
| CPU | 4 vCPU | **8 vCPU** |
| RAM | 8 GB | **16 GB** |
| Disk | 100 GB SSD | **150–200 GB NVMe** |
| Network | 1 Gbps | 1 Gbps |
| Access | RDP | RDP + Tailscale/SSH tunnel |

Video rendering is CPU-heavy. The AI calls are remote, so no GPU is needed.
Set the VPS timezone to **India Standard Time** — the Daily task starts at 05:30
and the upload step at 14:30, and `conductor.py` writes task times in local clock time.

---

## 2. Install the software

Install 64-bit versions and add them to the **system PATH** (not only your user PATH,
because scheduled tasks run under the task account).

1. **Python 3.14 x64** from python.org — tick “Add python.exe to PATH”.
   Verify: `py --version` and `py -m pip --version`.
2. **FFmpeg full build** (gyan.dev) — extract, add the `bin` folder to PATH.
   Verify: `ffmpeg -version` and `ffprobe -version`.
3. **yt-dlp** — `py -m pip install -U yt-dlp`, or the standalone exe on PATH.
   Verify: `yt-dlp --version`.
4. **Node.js 22 LTS** — needed by Command Code and the other AI CLIs.
5. **Command Code CLI**:
   ```powershell
   npm install -g command-code
   command-code --version
   ```
   Sign in with the same account that has GLM-5.3 Flash.
6. **Claude Code** (optional fallback / Commentator):
   install the Claude Code CLI and sign in, or skip it and run the Commentator on
   Command Code GLM too (step 5).
7. **Git** (optional, if you will clone instead of zip).

### Python packages

```powershell
cd C:\PopcornBuddies\movie_shorts_system
py -m pip install -r requirements.txt
```

`requirements.txt` covers Pillow, numpy, Google API, tzdata and OpenCV.
Install `rembg` and `onnxruntime` only if you will re-matte a new persona:

```powershell
py -m pip install rembg onnxruntime
```

### Fonts

The renderer uses these exact files:

```
C:\Windows\Fonts\arial.ttf
C:\Windows\Fonts\arialbd.ttf
C:\Windows\Fonts\seguiemj.ttf
```

They are normally present on Windows Server. If any is missing, copy it from your PC
into the same folder on the VPS.

---

## 3. Copy the project

Copy the **whole parent folder**, not only `movie_shorts_system`, because the renderer
reads `..\persona_matted`:

```
C:\PopcornBuddies\
  movie_shorts_system\
  persona_matted\
  videos_emote\
  matte_personas.py
```

On your PC, stop production first (see cutover). Then zip/copy:

- `movie_shorts_system\` **including** `pipeline\`, `ops\`, `clips\`, `assets\`, `out\`,
  `config.json`, `content.csv`, `uploads_log.csv`
- `persona_matted\`
- `videos_emote\`
- `matte_personas.py`

You can exclude `__pycache__\`, `ops\logs\`, and `clips\_src\` to save space.
Keep `out\` for now: the QC-passed videos that are waiting to upload live there.

**Do not copy stale locks**: delete these on the VPS after copying:

```
ops\state\conductor.lock
ops\state\now.json
ops\state\*.lock
```

If `ops\state\paused.json` says paused, set it to `false` (or run the resume action).

---

## 4. Copy the YouTube credentials

The code reads them from:

```
%LOCALAPPDATA%\PopcornBuddies\secrets\token.json
%LOCALAPPDATA%\PopcornBuddies\secrets\client_secret.json
```

On your PC these are currently at:

```
C:\Users\ganam\AppData\Local\PopcornBuddies\secrets\
```

Copy both files into the same `%LOCALAPPDATA%\PopcornBuddies\secrets\` path **on the VPS**.
Restrict the folder to the task user only.

Alternative: on the VPS run

```powershell
py youtube_upload.py --auth
```

and choose the **Popcorn Buddies** channel in the browser. Keep 2FA on.

---

## 5. AI engines on the VPS

Current local roles:

- Maker + Checker: Command Code → `z-ai/glm-5.3-flash`, effort `max`
- Commentator: OpenBot → `claude-opus-5-5`

OpenBot is a desktop app and is awkward on a server. Either:

**A. Simplest — run all three on Command Code GLM:**

```powershell
py ai.py set commentator --engine commandcode --model z-ai/glm-5.3-flash --effort high
py ai.py settings
```

**B. If you want Opus for the Commentator:** install and sign in to Claude Code on the VPS,
then:

```powershell
py ai.py set commentator --engine claude --model claude-opus-5-5 --effort high
```

Copy `ops\roles\settings.json` and `ops\roles\qualified.json` from your PC so the
qualified models are already recorded. Then verify:

```powershell
py ai.py settings
```

The first real AI call needs the `command-code` login to be valid for the VPS user. Test it:

```powershell
py ai.py ask "say ok"
```

(If the Commentator is still set to `openbot`, this will fail; switch it as above.)

---

## 6. Install the scheduled tasks

```powershell
cd C:\PopcornBuddies\movie_shorts_system
py conductor.py install
py conductor.py tasks
```

You should see `Daily`, `Weekly` and `Health`.

### Important: logon type

The generated tasks use `InteractiveToken`, which means **they only run while that
Windows user is logged on**. On a VPS that is fragile — disconnecting RDP can leave the
session in a state where the task does not run.

For each of the three tasks, open **Task Scheduler → \Popcorn Buddies → task → Properties
→ General** and select:

> **Run whether user is logged on or not**

Enter the VPS account password. Do this for Daily, Weekly and Health.

The task commands are:

```
Daily   : pythonw.exe "C:\PopcornBuddies\movie_shorts_system\conductor.py" daily
Weekly  : pythonw.exe "C:\PopcornBuddies\movie_shorts_system\conductor.py" weekly
Health  : pythonw.exe "C:\PopcornBuddies\movie_shorts_system\health.py"
```

Do not change the 05:30 start time unless the VPS timezone is not IST.

---

## 7. Verify before cutover

```powershell
py -m pytest -q
py pipeline.py check
py youtube_upload.py --dry-run
py health.py --quiet
py conductor.py daily --dry-run
```

Then run one real daily pass in the foreground and watch it:

```powershell
py conductor.py daily
```

Check `ops\logs\<today>\` and the control room.

### Dashboard

The dashboard listens only on `127.0.0.1:8765`:

```powershell
py dashboard.py --no-open
```

Open it through RDP, or tunnel it:

```powershell
ssh -L 8765:127.0.0.1:8765 user@your-vps
```

Do **not** expose port 8765 publicly; it has no login beyond a per-start token.

---

## 8. Cut over (only one machine may run the pipeline)

Two copies using the same YouTube channel and OAuth will double-upload and fight over
the queue. Do this in order:

1. On your PC, disable the local tasks:
   ```powershell
   schtasks /Change /TN "\Popcorn Buddies\Daily" /DISABLE
   schtasks /Change /TN "\Popcorn Buddies\Weekly" /DISABLE
   schtasks /Change /TN "\Popcorn Buddies\Health" /DISABLE
   ```
2. Stop local `drive.py`, `ai.py`, `conductor.py` and `dashboard.py` processes.
3. Wait for any active run to finish, then copy the state as in step 3.
4. Start the VPS tasks and run one daily pass.
5. Keep the local tasks disabled until the VPS has produced and uploaded successfully.

To roll back, reverse it: disable the VPS tasks, re-enable the local ones.

---

## 9. Network and IP warnings

- **YouTube uploads** work fine from a VPS through the official API.
- **yt-dlp downloads** often hit bot checks from datacenter IPs. Test early:
  ```powershell
  yt-dlp --flat-playlist --print "%(id)s | %(title)s" "ytsearch3:Movieclips The Shining"
  ```
  If blocked, use browser cookies on the VPS or prefer official sources. Do not use a
  VPN to pretend to be in the US; the channel country stays India.
- Allow outbound HTTPS for Command Code, Claude, YouTube and the clip sources.
- Do not expose RDP to the whole internet without a firewall/VPN.

---

## 10. Backups

Back up at least these, daily, to cloud storage:

```
pipeline\
ops\roles\
ops\state\health.json
ops\state\ai_calls.jsonl
config.json
content.csv
uploads_log.csv
%LOCALAPPDATA%\PopcornBuddies\secrets\
```

The VPS is now a single point of failure. A weekly zip outside the VPS is enough.

---

## Linux notes

A Linux VPS is cheaper, but this code is Windows-first. You would need to:

- replace `pythonw` with `python3`, and `taskkill /T /F` with process-group kill;
- replace `schtasks` tasks with cron/systemd timers (05:30 IST daily, hourly until 23:30,
  Friday weekly, hourly health);
- replace `C:\Windows\Fonts\arial*.ttf` with Linux font paths, and provide an emoji font
  (Segoe UI Emoji is not on Linux);
- make `keep_awake` a no-op (Windows API);
- test `opencv`, `Pillow`, FFmpeg and yt-dlp on the distro;
- check `ZoneInfo` has `tzdata`.

Unless you want to maintain that port, use a Windows VPS.
