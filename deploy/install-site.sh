#!/bin/bash
# 서버에서 jinnu 로 한 번 돌린다. 공개 페이지 기록을 매일 가져오게 한다. 다시 돌려도 된다.
#   bash install-site.sh <Cloudflare 계정 번호> <D1 번호>
# 토큰은 돌리면 물어본다. 화면과 명령 기록에 남지 않는다.
set -eu
[ "$(id -un)" = jinnu ] || { echo "서버의 jinnu 계정에서 돌려야 한다 (지금: $(id -un)@$(hostname))"; exit 1; }
[ $# = 2 ] || { echo "사용: bash install-site.sh <계정 번호> <D1 번호>"; exit 1; }
cd "$(dirname "$0")/.."
P=$HOME/podcast
[ -f "$P/py/pull_site.py" ] || { echo "아직 pull_site.py 가 배포되지 않았다. 5분쯤 뒤에 다시"; exit 1; }

echo "== 1. 토큰 =="
read -rsp "Cloudflare 토큰을 붙여 넣고 엔터 (화면에 안 보인다): " TOKEN; echo
TOKEN=$(printf %s "$TOKEN" | tr -d '[:space:]')
[ -n "$TOKEN" ] || { echo "토큰이 비었다. 바뀐 것 없음"; exit 1; }
( umask 077; printf 'CF_ACCOUNT_ID=%s\nCF_D1_ID=%s\nCF_API_TOKEN=%s\n' "$1" "$2" "$TOKEN" > "$P/py/site.env.new" )
mv "$P/py/site.env.new" "$P/py/site.env"
unset TOKEN
ls -l "$P/py/site.env"

echo "== 2. 표 만들기 (sudo 비밀번호가 필요할 수 있다) =="
sudo docker compose -f "$P/compose.yaml" exec -T db psql -U podcast -d podcast -v ON_ERROR_STOP=1 -q < sql/11-site-logs.sql
echo "표 준비됨"

echo "== 3. 처음 가져오기 =="
"$P/py/venv/bin/python" "$P/py/pull_site.py"

echo "== 4. 타이머 =="
sudo install -m 644 systemd/podcast-site.service systemd/podcast-site.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start podcast-site.service
sudo systemctl enable --now podcast-site.timer
sudo journalctl -u podcast-site -n 12 --no-pager -o cat
systemctl list-timers podcast-site.timer --no-pager | head -2
echo "== 설치 끝 =="
