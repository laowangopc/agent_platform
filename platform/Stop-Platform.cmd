@echo off
set PYTHONDONTWRITEBYTECODE=1
"D:\CodexRuntime\PRJ-202611-001\platform\venv\Scripts\python.exe" -B "%~dp0tools\unified_stack.py" stop %*
if errorlevel 1 pause
