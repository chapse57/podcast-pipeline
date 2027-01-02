"""run_daily.py: 하루 실행. 받기 -> 원본 보관 -> 넣기 -> 검사 -> 문제가 있으면 디스코드 알림.

12/10부터 운영 중이다. systemd 타이머가 08:30·20:30 KST에 jinnu 계정으로 부른다(systemd/python.conf). 그 전에는 bash 판(bash/podcast-daily)이 돌았다.
넣는 곳은 환경 변수 PODCAST_SCHEMA 로 정한다: 타이머는 public(진짜 표), 손으로 돌리면 기본값 py(연습용 자리).
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/run_daily.py
          ~/podcast/py/venv/bin/python ~/podcast/py/run_daily.py --test-alert   (알림 길만 시험)
끝날 때 0 = 합격, 1 = 문제 있음.
"""
import json
import socket
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from check_run import run_checks
from load_raw import ENV_FILE, SCHEMA, SOURCE, TERMS, connect, load_term, read_env

RAW = Path.home() / "podcast" / "py" / "raw"
SEARCH_URL = "https://itunes.apple.com/search?"
RETRIES = 2            # bash 의 curl --retry 2 와 같다: 처음 1번 + 다시 2번
RETRY_WAIT = 5         # 다시 받기 전에 쉬는 초
TERM_GAP = 3           # 검색 사이에 쉬는 초. 애플 안내의 한도가 1분에 20번쯤이라 검색어 20개를 한꺼번에 보내지 않는다
FETCH_LIMIT = 10 * 60  # 받기에 쓰는 시간 한도(초). 애플이 멈춰 있어도 systemd 가 끊는 20분 전에 끝내고 알림을 보낸다


def fetch(term, out_dir):
    """검색어 하나를 받아 원본을 저장한다. 실패하면 RETRIES 번까지 다시 받는다."""
    url = SEARCH_URL + urllib.parse.urlencode({"term": term, "entity": "podcast", "limit": 10})
    out = out_dir / (term.replace(" ", "-") + ".json")
    last_error = None
    for attempt in range(1 + RETRIES):
        if attempt:
            time.sleep(RETRY_WAIT)
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                body = response.read()
            json.loads(body)["resultCount"]          # JSON 이 맞는지, 채널 수 칸이 있는지
        except (OSError, ValueError, KeyError) as error:
            last_error = error
            continue
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.rename(out)
        return out, None
    return None, f"받기 실패: {term} ({last_error}, {1 + RETRIES}번 시도)"


def send_alert(webhook, problems, name="podcast-daily-py"):
    now = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%m-%d %H:%M")
    lines = [f"[{name}] 문제 {len(problems)}건 ({socket.gethostname()}, {now} KST)"]
    lines += [f"- {p}" for p in problems]
    message = "\n".join(lines)
    print(message)
    if not webhook:
        print("알림 주소 없음 (~/podcast/py/.env 에 DISCORD_WEBHOOK 가 없다)")
        return
    request = urllib.request.Request(
        webhook,
        data=json.dumps({"content": message}).encode(),
        # 디스코드는 파이썬 기본 User-Agent 를 막는다. 이름을 따로 붙인다
        headers={"Content-Type": "application/json", "User-Agent": f"{name}/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15):
            pass
        print("알림 보냄")
    except OSError as error:
        print(f"알림 보내기 실패 ({error})")


def main():
    webhook = read_env(ENV_FILE).get("DISCORD_WEBHOOK", "")

    if sys.argv[1:] == ["--test-alert"]:
        send_alert(webhook, ["알림 시험입니다. 고장 아님"])
        return 0

    since = datetime.now(timezone.utc).isoformat()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = RAW / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    problems = []
    print(f"== run_daily 시작 {since} (넣는 곳: {SCHEMA}) ==")

    # 1. 받기: DB 상태와 상관없이 먼저 받아서 원본을 남긴다
    fetched = []
    started = time.monotonic()
    for i, term in enumerate(TERMS):
        if time.monotonic() - started > FETCH_LIMIT:
            problems.append(f"받기 실패: {term} (받는 시간이 {FETCH_LIMIT // 60}분을 넘어 건너뜀)")
            continue
        if i:
            time.sleep(TERM_GAP)
        path, problem = fetch(term, out_dir)
        if problem:
            problems.append(problem)
        else:
            fetched.append((term, path))

    try:
        conn = connect()
    except psycopg.OperationalError as error:
        problems.append("DB 접속 실패: " + str(error).strip().splitlines()[0])
        conn = None

    if conn:
        with conn:
            # 2. 넣기 (제약에 걸리면 이 검색어는 통째로 안 들어간다)
            for term, path in fetched:
                try:
                    results = json.loads(path.read_bytes()).get("results") or []
                    found, inserted, status = load_term(conn, term, results)
                    print(f"  {term}: found {found} / inserted {inserted} / {status}")
                except (ValueError, AttributeError, psycopg.Error) as error:
                    problems.append(f"넣기 실패: {term} ({str(error).strip().splitlines()[0]})")

            # 3. 검사
            try:
                problems += run_checks(conn, SCHEMA, SOURCE, since)
            except psycopg.Error as error:
                problems.append("검사 자체가 실패: " + str(error).strip().splitlines()[0])

    print(f"  원본 보관: {out_dir} ({len(list(out_dir.glob('*.json')))}개 파일)")
    # "참고:" 줄은 실패로 보지 않는다. 저널에만 남기고 알림은 보내지 않는다 (2026-12-14)
    notes = [p for p in problems if p.startswith("참고: ")]
    problems = [p for p in problems if not p.startswith("참고: ")]
    for note in notes:
        print(f"  {note}")
    if not problems:
        print("== 합격 ==" if not notes else f"== 합격 (참고 {len(notes)}건) ==")
        return 0

    # 4. 알림
    print("== 불합격 ==")
    send_alert(webhook, problems)
    return 1


if __name__ == "__main__":
    sys.exit(main())
