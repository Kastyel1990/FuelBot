FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Все зависимости ставятся готовыми wheel-колёсами (manylinux) — компилятор не
# нужен. Это делает сборку лёгкой и быстрой даже на слабом сервере.
# --only-binary=:all: гарантирует, что ничего не будет собираться из исходников.
COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install --only-binary=:all: -r requirements.txt

COPY . .

# entrypoint применяет миграции и запускает бота.
RUN chmod +x /app/docker-entrypoint.sh
ENTRYPOINT ["/app/docker-entrypoint.sh"]
