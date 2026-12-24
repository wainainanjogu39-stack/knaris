@echo off
rem Roll the backend back to the previous deployment (GitHub -> Render).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1" -Rollback
pause
