#!/usr/bin/env sh
set -e

echo "[entrypoint] Ожидаю готовности PostgreSQL ($POSTGRES_HOST:$POSTGRES_PORT)..."
python - <<'PY'
import os, socket, time
host = os.environ.get("POSTGRES_HOST", "postgres")
port = int(os.environ.get("POSTGRES_PORT", "5432"))
for _ in range(60):
    try:
        with socket.create_connection((host, port), timeout=2):
            print("[entrypoint] PostgreSQL доступен.")
            break
    except OSError:
        time.sleep(1)
else:
    raise SystemExit("[entrypoint] PostgreSQL не поднялся за 60с")
PY

echo "[entrypoint] Применяю миграции Alembic..."
alembic upgrade head

echo "[entrypoint] Запускаю бота..."
exec python -m app.main
