@echo off
rem Opens the Popcorn Buddies control room (http://127.0.0.1:8765) in your browser.
cd /d "%~dp0"
start "Popcorn Buddies dashboard" /min py dashboard.py
