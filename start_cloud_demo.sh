#!/usr/bin/env bash
set -eu

export M_FLOW_CLOUD_DEMO=1
export M_FLOW_REVIEW_PROVIDER=groq
export M_FLOW_DATABASE_BACKEND=sqlite
export M_FLOW_DATABASE=/tmp/mflow-defense-demo.db
export M_FLOW_PUBLIC_URL=https://mflow-ai-demo-minich.onrender.com
export M_FLOW_SECRET_KEY="${M_FLOW_SECRET_KEY:-$(python -c 'import secrets; print(secrets.token_urlsafe(48))')}"
unset DATABASE_URL DATABASE_URL_UNPOOLED M_FLOW_TEACHER_USER M_FLOW_TEACHER_PASSWORD
unset M_FLOW_MAIL_FROM M_FLOW_MAIL_API_KEY M_FLOW_OLLAMA_MODEL

if tessdata="$(python scripts/prepare_demo_ocr.py)"; then
  export TESSDATA_PREFIX="$tessdata"
  export PATH="$PWD/scripts/demo-bin:$PATH"
else
  echo 'Demo OCR was not initialized. PDF text and spreadsheets remain available.' >&2
fi

python seed_cloud_demo.py
exec gunicorn --workers 1 --threads 4 --timeout 120 --bind "0.0.0.0:${PORT:-10000}" cloud_demo:app
