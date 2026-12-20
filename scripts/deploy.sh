#!/usr/bin/env bash
# Деплой на VPS: git pull + docker compose up --build. Запуск из любой папки: ./scripts/deploy.sh
#   ./scripts/deploy.sh               обновить код с origin/main, пересобрать, дождаться healthy
#   ./scripts/deploy.sh --rollback    вернуться на коммит, который был до последнего деплоя
#   ./scripts/deploy.sh --force       пересобрать даже без новых коммитов / без папки data
#   ./scripts/deploy.sh --no-backup   не делать копию data*/ перед деплоем
# Ветка: DEPLOY_BRANCH (по умолчанию main). Копии баз: ../backups/<проект>/, хранится 7 последних.
set -euo pipefail

BRANCH="${DEPLOY_BRANCH:-main}"
KEEP=7
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PROJECT="$(basename "$PWD")"

FORCE=0 BACKUP=1 ROLLBACK=0
for a in "$@"; do
  case "$a" in
    --force) FORCE=1 ;;
    --no-backup) BACKUP=0 ;;
    --rollback) ROLLBACK=1 ;;
    -h | --help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "неизвестный параметр: $a (см. --help)"; exit 2 ;;
  esac
done
die() { echo "ОШИБКА: $*" >&2; exit 1; }

# compose проверяет, что все env_file существуют (.env, .env.new …)
docker compose config --quiet || die "docker-compose.yml/env_file не в порядке"
for d in data data-new; do
  if grep -q "\./$d:" docker-compose.yml && [ ! -d "$d" ] && [ "$FORCE" = 0 ]; then
    die "нет папки $d — запуск не из той папки или базы не перенесены (если так и надо: --force)"
  fi
done

if [ "$ROLLBACK" = 1 ]; then
  [ -f .git/deploy-prev ] || die "нет сохранённого предыдущего коммита"
  prev=$(cat .git/deploy-prev); cur=$(git rev-parse HEAD)
  git reset -q --hard "$prev"; echo "$cur" > .git/deploy-prev
  echo "откат: $(git log -1 --format='%h %s')"
else
  git diff --quiet HEAD -- || die "в проекте есть локальные изменения отслеживаемых файлов (git status) — отмените или закоммитьте"
  git fetch -q origin "$BRANCH"
  if [ "$(git rev-parse HEAD)" = "$(git rev-parse FETCH_HEAD)" ] && [ "$FORCE" = 0 ]; then
    echo "уже актуально: $(git log -1 --format='%h %s')"; exit 0
  fi
  echo "новые коммиты:"; git log --oneline HEAD..FETCH_HEAD | head -20
  git rev-parse HEAD > .git/deploy-prev
  git merge -q --ff-only FETCH_HEAD || die "не fast-forward: ветка на сервере разошлась с origin"
  echo "деплой: $(git log -1 --format='%h %s')"
fi

if [ "$BACKUP" = 1 ]; then
  dirs=(); for d in data data-new; do [ -d "$d" ] && dirs+=("$d"); done
  if [ "${#dirs[@]}" -gt 0 ]; then
    mkdir -p "../backups/$PROJECT"
    tar -czf "../backups/$PROJECT/$(date +%Y%m%d-%H%M%S).tgz" "${dirs[@]}"
    # shellcheck disable=SC2012
    ls -1t "../backups/$PROJECT"/*.tgz | tail -n +$((KEEP + 1)) | xargs -r rm -f
    echo "копия баз: ../backups/$PROJECT/ (хранится $KEEP)"
  fi
fi

docker compose up -d --build --remove-orphans
docker image prune -f > /dev/null

# ждём, пока все контейнеры станут healthy/running (до ~3 минут)
fail=0
for id in $(docker compose ps -q); do
  name=$(docker inspect -f '{{.Name}}' "$id" | tr -d /); ok=0; s=missing
  for _ in $(seq 1 18); do
    s=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id")
    if [ "$s" = healthy ] || [ "$s" = running ]; then ok=1; break; fi
    sleep 10
  done
  echo "$name: $s"
  if [ "$ok" != 1 ]; then fail=1; docker logs --tail 40 "$id" || true; fi
done
docker compose ps
[ "$fail" = 0 ] || die "контейнер не поднялся — откат: ./scripts/deploy.sh --rollback"
echo "готово"
