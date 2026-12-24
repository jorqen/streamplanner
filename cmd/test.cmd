@echo off
cd /d "%~dp0.."
set "PYTHONIOENCODING=utf-8"
python -m unittest discover -s tests -v
