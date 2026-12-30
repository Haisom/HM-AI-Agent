@echo off
setlocal
python -B "%~dp0main.py" %*
exit /b %errorlevel%
