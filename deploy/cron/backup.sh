#!/bin/sh
# 每天把 MosaelCloud 的 Postgres 导出一份 custom-format dump。
#
# - 先写 *.tmp,`pg_restore --list` 校验通过后才改名成正式文件;
# - 同时写 .sha256,恢复前可以先核对;
# - 只保留最近 BACKUP_RETENTION_DAYS 天;不会删别的文件;
# - 备份在宿主 ./backups/ 下,容器重建不会丢,但**不是异地备份**。

set -eu

interval="${BACKUP_INTERVAL_SECONDS:-86400}"
retention="${BACKUP_RETENTION_DAYS:-14}"
case "$interval" in ''|*[!0-9]*) echo "[backup] BACKUP_INTERVAL_SECONDS 必须是整数" >&2; exit 2;; esac
case "$retention" in ''|*[!0-9]*) echo "[backup] BACKUP_RETENTION_DAYS 必须是整数" >&2; exit 2;; esac
[ "$interval" -ge 1 ] || { echo "[backup] BACKUP_INTERVAL_SECONDS 必须大于 0" >&2; exit 2; }
[ "$retention" -ge 1 ] || { echo "[backup] BACKUP_RETENTION_DAYS 必须大于 0" >&2; exit 2; }

mkdir -p /backups
tmp=""
cleanup() { [ -z "$tmp" ] || rm -f "$tmp"; }
trap cleanup EXIT INT TERM

while :; do
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  final="/backups/mosael-${stamp}.dump"
  tmp="/backups/.mosael-${stamp}.dump.tmp"
  echo "[backup] $(date -u +%Y-%m-%dT%H:%M:%SZ) starting ${final}"

  if pg_dump --format=custom --compress=9 --no-owner --no-privileges --file="$tmp" "$PGDATABASE"; then
    pg_restore --list "$tmp" >/dev/null
    mv "$tmp" "$final"
    tmp=""
    (cd /backups && sha256sum "$(basename "$final")") > "${final}.sha256"
    echo "[backup] wrote ${final} ($(wc -c < "$final") bytes)"
  else
    echo "[backup] pg_dump failed; keeping previous backups" >&2
  fi

  find /backups -type f \( -name 'mosael-*.dump' -o -name 'mosael-*.dump.sha256' \) -mtime +"$retention" -delete
  sleep "$interval"
done
