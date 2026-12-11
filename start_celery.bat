
@echo off
title MailMind AI - Celery Worker

cd /d "%~dp0"
call "%~dp0..\myclass\Scripts\activate.bat"

celery -A project worker -l info --pool=solo

pause
