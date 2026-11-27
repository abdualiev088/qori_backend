#!/usr/bin/env bash
# Render runs this on every deploy (each push to main).
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
