#!/bin/bash
# Entrypoint script: escolhe entre dev server (Flask) ou production (Gunicorn)

set -e

# Read environment
FLASK_ENV=${FLASK_ENV:-production}
FLASK_DEBUG=${FLASK_DEBUG:-0}
PORT=${PORT:-5000}
WORKERS=${WORKERS:-4}
GUNICORN_TIMEOUT=${GUNICORN_TIMEOUT:-300}  # a sincronizacao com o GLPI pode levar minutos

# Create database if needed
python -c "
import os
from pathlib import Path
from app import app, db, migrate_from_kv

with app.app_context():
    db.create_all()
    migrate_from_kv()
"

# Run appropriate server
if [ "$FLASK_ENV" = "development" ] || [ "$FLASK_DEBUG" = "1" ]; then
    echo "🔧 Running in DEVELOPMENT mode (Flask dev server)"
    echo "⚠️  Debug: ON"
    python app.py
else
    echo "🚀 Running in PRODUCTION mode (Gunicorn)"
    echo "✅ Debug: OFF"
    exec gunicorn \
        --bind 0.0.0.0:$PORT \
        --workers $WORKERS \
        --worker-class sync \
        --worker-tmp-dir /dev/shm \
        --max-requests 1000 \
        --max-requests-jitter 50 \
        --timeout $GUNICORN_TIMEOUT \
        --access-logfile - \
        --error-logfile - \
        --log-level info \
        app:app
fi
