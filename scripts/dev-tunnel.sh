#!/usr/bin/env sh
# Одной командой: поднимает PostgreSQL, Redis, временный HTTPS-туннель cloudflared
# и бота с включённым Mini App, автоматически подставляя URL туннеля.
#
# Использование (на Linux-сервере/VM с Docker):
#   ./scripts/dev-tunnel.sh
#
# Требуется заполненный .env (BOT_TOKEN, SUPER_ADMIN_IDS, POSTGRES_PASSWORD).
set -e

COMPOSE="docker compose -f docker-compose.yml -f docker-compose.dev.yml"

echo "[1/4] Поднимаю PostgreSQL, Redis и туннель cloudflared…"
$COMPOSE up -d --build postgres redis cloudflared

echo "[2/4] Жду публичный URL туннеля (до ~60 сек)…"
URL=""
i=0
while [ $i -lt 30 ]; do
  URL=$($COMPOSE logs cloudflared 2>/dev/null \
        | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -n1 || true)
  [ -n "$URL" ] && break
  i=$((i + 1))
  sleep 2
done

if [ -z "$URL" ]; then
  echo "❌ Не удалось получить URL туннеля."
  echo "   Посмотрите логи:  $COMPOSE logs cloudflared"
  exit 1
fi
echo "    URL туннеля: $URL"

echo "[3/4] Запускаю бота с MINIAPP_URL=$URL …"
MINIAPP_URL="$URL" $COMPOSE up -d --build bot

echo "[4/4] Готово!"
echo "──────────────────────────────────────────────"
echo " Mini App URL : $URL"
echo " Откройте бота в Telegram → кнопка-меню слева от поля ввода"
echo "              или кнопка «🌐 Открыть приложение»."
echo ""
echo " Проверка сервера:   curl $URL/api/me   (ожидается 401 — это норма)"
echo " Логи бота:          $COMPOSE logs -f bot"
echo " Остановить всё:     $COMPOSE down"
echo "──────────────────────────────────────────────"
echo "ВАЖНО: если перезапустите cloudflared, URL сменится — запустите скрипт снова."
