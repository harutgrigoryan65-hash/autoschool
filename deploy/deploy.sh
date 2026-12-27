#!/usr/bin/env bash
# Обновление бота на сервере из GitHub: git pull → зависимости → перезапуск.
# Запуск: ssh root@<сервер> /opt/autoschool/app/deploy/deploy.sh
set -euo pipefail

APP_DIR=/opt/autoschool/app
APP_USER=autoschool
SERVICE=autoschool-bot
WEB_SERVICE=autoschool-web
WEB_HEALTH=http://127.0.0.1:8099/health
BRANCH="${1:-main}"

cd "$APP_DIR"
as_app() { sudo -u "$APP_USER" -H "$@"; }

before=$(as_app git rev-parse --short HEAD)
as_app git fetch --prune origin
as_app git checkout -q "$BRANCH"
as_app git pull --ff-only -q origin "$BRANCH"
after=$(as_app git rev-parse --short HEAD)

if [ "$before" = "$after" ]; then
    echo "Новых коммитов нет ($after), всё равно перезапускаю"
else
    echo "Обновлено: $before → $after"
    as_app git log --oneline "$before..$after"
fi

as_app .venv/bin/pip install -q -r requirements.txt

# Сначала веб-экзамен: кнопка в боте не должна вести на неработающую страницу.
if systemctl is-enabled -q "$WEB_SERVICE" 2>/dev/null; then
    systemctl restart "$WEB_SERVICE"
    for _ in $(seq 1 20); do
        curl -fsS -m 2 -o /dev/null "$WEB_HEALTH" 2>/dev/null && break
        sleep 1
    done
    if curl -fsS -m 2 -o /dev/null "$WEB_HEALTH"; then
        echo "✅ $WEB_SERVICE запущен"
    else
        echo "❌ $WEB_SERVICE не отвечает, последние логи:"
        journalctl -u "$WEB_SERVICE" -n 30 --no-pager -o cat
        exit 1
    fi
fi

# Перезапуск бота это около 10 секунд молчания в чате, поэтому только когда менялся его код.
if [ "$before" != "$after" ] && systemctl is-active -q "$SERVICE" \
    && ! as_app git diff --name-only "$before" "$after" | grep -qvE '^(web|tests|deploy)/|\.md$'; then
    echo "✅ $SERVICE не менялся, работает дальше"
    exit 0
fi

systemctl restart "$SERVICE"
for _ in $(seq 1 30); do
    journalctl -u "$SERVICE" --since "-30s" -o cat | grep -q "Run polling" && break
    sleep 1
done

if systemctl is-active -q "$SERVICE" && journalctl -u "$SERVICE" --since "-30s" -o cat | grep -q "Run polling"; then
    echo "✅ $SERVICE запущен на $after"
else
    echo "❌ $SERVICE не поднялся, последние логи:"
    journalctl -u "$SERVICE" -n 30 --no-pager -o cat
    exit 1
fi
