@echo off
rem Remove ClipShift (asks before deleting your projects).
rem ClipShift'i kaldirir (projelerinizi silmeden once sorar).
cd /d "%TEMP%"
rem "(goto)" ends this batch file first, so cmd does not look for it after it was deleted.
(goto) 2>nul & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1" %*
