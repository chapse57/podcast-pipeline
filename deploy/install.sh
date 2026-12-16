#!/bin/bash
# 서버에서 jinnu 로 한 번 돌린다. 배포 스크립트를 놓고, 지금 코드를 기준으로 삼고, 타이머를 켠다.
# 운영 코드와 DB 는 바꾸지 않는다. 다시 돌려도 된다.
set -eu
[ "$(id -un)" = jinnu ] || { echo "서버의 jinnu 계정에서 돌려야 한다 (지금: $(id -un)@$(hostname))"; exit 1; }
cd "$(dirname "$0")/.."
D=$HOME/podcast/deploy
mkdir -p "$D"
cp deploy/deploy.py deploy/smoke.py "$D/"
echo "== 1. 지금 코드를 기준으로 삼기 =="
python3 "$D/deploy.py" --adopt
echo "== 2. 타이머 (sudo 비밀번호가 필요할 수 있다) =="
sudo install -m 644 systemd/podcast-deploy.service systemd/podcast-deploy.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now podcast-deploy.timer
systemctl list-timers podcast-deploy.timer --no-pager | head -2
echo "== 설치 끝 =="
