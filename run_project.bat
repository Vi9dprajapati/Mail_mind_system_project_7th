
@echo off
title MailMind AI - Django Server

cd /d "%~dp0"

start "MailMind Celery Worker" cmd /k ""%~dp0start_celery.bat""

call "%~dp0..\myclass\Scripts\activate.bat"

python manage.py runserver

pause
