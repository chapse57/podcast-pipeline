#!/usr/bin/env bash
# Python 전용 DB 계정을 만들고, 비밀번호를 jinnu 만 읽는 파일에 둔다.
# 비밀번호는 여기서 새로 만들어지고 화면에 찍히지 않는다. 다시 돌리면 새 비밀번호로 바뀐다.
# SQL 은 한 묶음(-1)으로 돈다. 중간에 실패하면 DB 도 파일도 예전 그대로 남는다.
set -euo pipefail
DIR=/home/jinnu/podcast
ENV_FILE="$DIR/py/.env"

umask 077
trap 'rm -f "$ENV_FILE.tmp"' EXIT
pw=$(openssl rand -hex 16)
printf 'PY_DB_USER=podcast_py\nPY_DB_PASSWORD=%s\n' "$pw" > "$ENV_FILE.tmp"

{ printf "\\\\set pw '%s'\n" "$pw"; cat "$DIR/import/07-py-role.sql"; } |
  sudo docker compose -f "$DIR/compose.yaml" exec -T db \
    psql -U podcast -d podcast -X -q -At -1 -v ON_ERROR_STOP=1

mv "$ENV_FILE.tmp" "$ENV_FILE"
echo "비밀번호 파일: $ENV_FILE ($(stat -c '%A %U' "$ENV_FILE"))"
