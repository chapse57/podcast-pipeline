"""pull_site.py: 공개 페이지의 기록(누른 것, 검색한 말, 의견)을 Cloudflare D1 에서 서버 DB 로 가져온다.

systemd 타이머가 매일 20:40 KST 에 부른다(20:45 백업에 같이 들어간다). 지난번 이후의 새 줄만 가져온다.
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/pull_site.py
읽기 전용 토큰을 쓰므로 원본은 바꿀 수 없다. 주소와 토큰은 ~/podcast/py/site.env 에 있다.
끝날 때 0 = 합격, 1 = 문제 있음(디스코드 알림).
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import psycopg

from load_raw import ENV_FILE, connect, read_env
from run_daily import RETRIES, RETRY_WAIT, send_alert

SITE_ENV = Path.home() / "podcast" / "py" / "site.env"      # CF_ACCOUNT_ID, CF_D1_ID, CF_API_TOKEN
API = os.environ.get("SITE_API", "https://api.cloudflare.com/client/v4")
PAGE = 1000            # 한 번에 받는 줄 수
TABLES = {
    "events": ("visit", "n", "event", "target", "sec"),
    "searches": ("visit", "n", "q", "hits"),
    "reports": ("kind", "episode", "body"),
}


class Problem(Exception):
    """사람이 봐야 하는 일. 이 표는 이번에 아무것도 넣지 않는다."""


def ask(env, sql):
    """D1 에 SELECT 하나를 보내고 줄 목록을 받는다. 연결이 안 되거나 저쪽 고장(5xx)이면 RETRIES 번 더."""
    request = urllib.request.Request(
        f"{API}/accounts/{env['CF_ACCOUNT_ID']}/d1/database/{env['CF_D1_ID']}/query",
        data=json.dumps({"sql": sql}).encode(), method="POST",
        headers={"Authorization": f"Bearer {env['CF_API_TOKEN']}", "Content-Type": "application/json",
                 "User-Agent": "podcast-site/1.0"})
    for attempt in range(1 + RETRIES):
        if attempt:
            time.sleep(RETRY_WAIT)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                answer = json.load(response)
            if not answer["success"]:
                raise Problem(f"D1 이 거절함: {answer.get('errors')}")
            return answer["result"][0]["results"]
        except urllib.error.HTTPError as error:
            if error.code < 500:           # 토큰이나 주소가 틀린 것. 다시 해도 같다
                raise Problem(f"D1 이 거절함: HTTP {error.code} {error.read(300).decode(errors='replace')}")
            last_error = error
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            last_error = error
    raise Problem(f"D1 받기 실패: {last_error} ({1 + RETRIES}번 시도)")


def same(theirs, ours):
    """원본의 한 줄과 옮겨 둔 한 줄이 같은가. 시각은 글자가 아니라 시각으로 비교한다."""
    at = datetime.fromisoformat(theirs[1].replace("Z", "+00:00"))
    return (theirs[0], at, *theirs[2:]) == tuple(ours)


def pull(conn, env, table):
    """표 하나를 한 묶음(트랜잭션)으로 가져온다. (새 줄 수, 전체 줄 수)를 돌려준다."""
    cols = ("id", "at", *TABLES[table])
    names = ", ".join(cols)
    marks = ", ".join(["%s", "%s::timestamptz", *["%s"] * len(TABLES[table])])
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"select {names} from site.{table} order by id desc limit 1")
        mine = cur.fetchone()
        last, new = (mine[0] if mine else 0), 0

        if mine:
            # D1 은 맨 끝 줄을 지우면 그 번호를 다시 쓴다. 그러면 "번호가 더 큰 것만" 받아서는
            # 새 줄을 말없이 놓친다. 그래서 지난번 마지막 줄이 원본에 그대로 있는지부터 본다
            theirs = ask(env, f"SELECT {names} FROM {table} WHERE id = {last}")
            if not theirs or not same([theirs[0][c] for c in cols], mine):
                raise Problem(f"지난번 마지막 줄(번호 {last})이 원본에서 지워졌거나 바뀜. 이 표는 가져오지 않음")

        while True:
            rows = ask(env, f"SELECT {names} FROM {table} WHERE id > {last} ORDER BY id LIMIT {PAGE}")
            if rows:
                cur.executemany(f"insert into site.{table} ({names}) values ({marks})",
                                [[row[c] for c in cols] for row in rows])
                last, new = rows[-1]["id"], new + len(rows)
            if len(rows) < PAGE:
                break

        cur.execute(f"select count(*) from site.{table}")
        total = cur.fetchone()[0]
    return new, total, last


def lost_steps(conn):
    """n 이 중간에 비는 방문 수. 휴대폰이 끊겨 기록이 안 온 것이라 고장은 아니다. 아직 보고 있는 방문은 뺀다."""
    return conn.execute(
        "select count(*) from (select visit from"
        " (select visit, n, at from site.events union all select visit, n, at from site.searches) s"
        " group by visit having max(n) <> count(*) and max(at) < now() - interval '1 hour') g").fetchone()[0]


def main():
    webhook = read_env(ENV_FILE).get("DISCORD_WEBHOOK", "")
    problems = []
    print("== pull_site 시작 ==")
    try:
        env = read_env(SITE_ENV)
        missing = [k for k in ("CF_ACCOUNT_ID", "CF_D1_ID", "CF_API_TOKEN") if not env.get(k)]
        if missing:
            raise Problem(f"{SITE_ENV} 에 없는 값: {', '.join(missing)}")
        with connect() as conn:
            for table in TABLES:
                new, total, problem = 0, None, None
                try:
                    new, total, last = pull(conn, env, table)
                    # 가져온 데까지의 줄 수가 원본과 같은가 (그 사이 새로 생긴 줄은 번호가 더 크다)
                    there = ask(env, f"SELECT count(*) AS c FROM {table} WHERE id <= {last}")[0]["c"]
                    print(f"  {table}: 새로 {new} / 전체 {total} / 원본 {there}")
                    if there != total:
                        problem = f"줄 수가 다름: 서버 {total} / 원본 {there}"
                except (Problem, psycopg.Error) as error:
                    problem = str(error).strip().splitlines()[0]
                if problem:
                    problems.append(f"{table}: {problem}")
                conn.execute("insert into site.pulls (tbl, new_rows, total, problem) values (%s, %s, %s, %s)",
                             (table, new, total, problem))
            lost = lost_steps(conn)
            if lost:
                print(f"  참고: 중간 기록이 빠진 방문 {lost}개")
    except (Problem, psycopg.Error, OSError) as error:
        problems.append(str(error).strip().splitlines()[0])

    if not problems:
        print("== 합격 ==")
        return 0
    print("== 불합격 ==")
    send_alert(webhook, problems, "podcast-site")
    return 1


if __name__ == "__main__":
    sys.exit(main())
