import sys
from pathlib import Path

import psycopg

ENV_FILE = Path.home() / "podcast" / "py" / ".env"


def read_env(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


CHECKS = [
    ("진짜 표 읽기", "select count(*) from shows", True),
    ("진짜 표에서 지우기", "delete from shows where false", False),
    ("진짜 표에 넣기", "insert into runs select * from runs where false", True),
    ("스냅샷 표 고치기", "update show_snapshots set src = src where false", True),
    ("다른 진짜 표 고치기", "update shows set title = title where false", False),
    ("진짜 표 비우기", "truncate runs", False),
    ("진짜 자리에 표 만들기", "create table public.perm_test (n int)", False),
    ("진짜 표 없애기", "drop table show_snapshots", False),
    ("연습용 자리에 표 만들기", "create table py.perm_test (n int)", True),
]

env = read_env(ENV_FILE)

try:
    conn = psycopg.connect(
        host="127.0.0.1",
        port=5432,
        user=env["PY_DB_USER"],
        password=env["PY_DB_PASSWORD"],
        dbname="podcast",
        connect_timeout=10,
    )
except psycopg.OperationalError as error:
    print("DB 접속 실패:", str(error).strip())
    sys.exit(1)

wrong = 0
with conn:
    with conn.cursor() as cur:
        cur.execute("select current_user")
        print("접속한 계정:", cur.fetchone()[0])
    conn.rollback()

    for label, sql, should_work in CHECKS:
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
            worked, detail = True, "됨"
        except psycopg.Error as error:
            worked, detail = False, "거부: " + str(error).strip().splitlines()[0]
        conn.rollback()

        expected = "예상대로" if worked == should_work else "예상과 다름"
        if worked != should_work:
            wrong += 1
        print(f"  {label}: {detail} ({expected})")

if wrong:
    print(f"== 예상과 다른 것 {wrong}개 ==")
    sys.exit(1)
print("== 권한이 의도대로 걸림 (시험한 것은 전부 되돌림) ==")
