#!/bin/sh
# Bond day: switch the Daily run back on once 19_twilight's redo is finished (so two runs never work one video).
cd "$(dirname "$0")/.."
for i in $(seq 1 240); do
  s=$(PYTHONIOENCODING=utf-8 py -c "import pipeline as pl;print(pl.load('19_twilight')['status'])")
  case "$s" in qc_passed|scheduled|rejected) break;; esac
  powershell -NoProfile -Command "if (-not (Get-CimInstance Win32_Process | Where-Object { \$_.CommandLine -match 'drive.py.*19_twilight' })) { exit 3 }" || break
  sleep 60
done
powershell -NoProfile -Command "Enable-ScheduledTask -TaskPath '\Popcorn Buddies\' -TaskName 'Daily' | Out-Null; (Get-ScheduledTask -TaskPath '\Popcorn Buddies\' -TaskName 'Daily').State"
echo "twilight: $s"
