@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-on-device.ps1" %*
pause
