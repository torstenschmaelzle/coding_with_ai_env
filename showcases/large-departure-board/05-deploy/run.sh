#!/usr/bin/env sh
# trace: ART-001, NOD-002
# Run without Docker: a virtual environment next to the code.
set -e
cd "$(dirname "$0")/../03-code"
python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 "$@"
