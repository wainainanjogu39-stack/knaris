@echo off
rem KNARIS deploy for Windows - double-click. Uses built-in PowerShell, installs nothing.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1"
pause
