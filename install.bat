@echo off
rem GoldBot Pro - installation en double-clic (si les fichiers sont deja sur le VPS)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
pause
