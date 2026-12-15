#!/usr/bin/env bash
# Повна перевірка з нуля в ізольованому compose-проєкті (дані клубу не чіпає):
#   1. збірка й старт db + app;
#   2. усі тести (unit, API на справжньому Postgres, перехресні з симулятором);
#   3. e2e: симулятор проводить перегони і звіряє відповідь застосунку з еталоном;
#   4. дані переживають `docker compose down` і повторний `up`.
#
#   scripts/verify.sh                         # рідна архітектура
#   PLATFORM=linux/amd64 scripts/verify.sh    # amd64 (на Apple Silicon — через емуляцію)
#   PLATFORM=linux/arm64 scripts/verify.sh
set -euo pipefail
cd "$(dirname "$0")/.."

export APP_PORT="${APP_PORT:-18000}"
[[ -n "${PLATFORM:-}" ]] && export DOCKER_DEFAULT_PLATFORM="$PLATFORM"
PROJECT="pigeon-verify"
URL="http://localhost:${APP_PORT}"
dc() { docker compose -p "$PROJECT" "$@"; }
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
trap 'dc down -v >/dev/null 2>&1 || true' EXIT

step "Збірка і старт (платформа: ${PLATFORM:-рідна})"
if [[ -n "${PLATFORM:-}" ]]; then
  # Локальний кеш може мати образи лише рідної архітектури — довантажуємо потрібну.
  docker pull -q --platform "$PLATFORM" postgres:16-alpine
  docker pull -q --platform "$PLATFORM" python:3.12-slim
fi
dc up -d --build --wait db app
dc exec -T app python -c "import platform; print('архітектура контейнера:', platform.machine())"

step "Тести"
dc run --rm app pytest -q -p no:cacheprovider

step "E2E: симулятор проти застосунку (exit 1 при розбіжності з еталоном)"
dc run --rm simulator python -m simulator --once --fast

step "Дані переживають down / up"
curl -fsS -X POST "$URL/events" -H 'content-type: application/json' \
  -d '{"type":"race","race_id":"VERIFY","release_at":"2026-06-01T06:00:00Z","entries":[{"ring":"UA-1","loft_id":"L1"}],"distances_m":{"L1":120000}}' >/dev/null
curl -fsS -X POST "$URL/events" -H 'content-type: application/json' \
  -d '{"type":"arrival","timer_id":"VT","seq":1,"race_id":"VERIFY","ring":"UA-1","clock":"2026-06-01T08:00:00Z"}' >/dev/null
dc down
dc up -d --wait db app
got="$(curl -fsS "$URL/races/VERIFY/results")"
expected='[{"ring":"UA-1","speed_m_per_min":1000.0}]'
if [[ "$got" != "$expected" ]]; then
  echo "очікували $expected, отримали $got" >&2
  exit 1
fi
echo "після down/up: $got"

step "УСЕ ГАРАЗД"
