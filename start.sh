#!/usr/bin/env bash
# Start the pharmacy app (Linux / macOS).
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt waitress
else
  . venv/bin/activate
fi
echo "Pharmacy is running at http://localhost:5000  (Ctrl+C to stop)"
exec waitress-serve --listen=0.0.0.0:5000 --call pharmacy:create_app
