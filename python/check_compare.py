"""check_compare.py: 검사를 daily-check.sql(기준)과 check_run.py(Python)로 각각 돌려 결과를 비교한다.

parallel_run.sh 를 돌린 뒤에 쓴다. 같은 데이터(pyref)를 놓고 두 검사를 돌린다.
일부러 고장 낸 상황 7가지도 만들어 보고, 끝나면 전부 되돌린다(rollback). 진짜 표는 안 건드린다.
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/check_compare.py
"""
import re
import sys
from pathlib import Path

from check_run import MAX_NEW_FAILURES, N_TERMS, run_checks
from load_raw import connect

SQL_FILE = Path.home() / "podcast" / "import" / "daily-check.sql"
SCHEMA = "pyref"
SOURCE = "server"   # pyref 는 collect.sql 이 넣어서 출처가 server 다

# (이름, 고장 내는 SQL). %(since)s 는 이번에 넣은 시각
SCENARIOS = [
    ("그대로", None),
    ("검색어 하나의 기록이 빠짐",
     "delete from runs where term = 'politics' and ranat >= %(since)s::timestamptz"),
    ("ok 가 아닌 실행",
     "update runs set status = 'no_results' where term = 'running' and ranat >= %(since)s::timestamptz"),
    ("넣었다는 수와 실제가 다름",
     "update runs set inserted = 1 where term = 'startup' and ranat >= %(since)s::timestamptz"),
    ("중복 방지가 꺼진 모양",
     "update runs set inserted = found where term = 'running' and ranat >= %(since)s::timestamptz"),
    ("failures 가 한꺼번에 늘어남",
     "insert into failures (failedat, searchterm, errortype)"
     " select now(), 'test', 'no_rss' from generate_series(1, 5)"),
    ("어제 실행이 없음",
     "update runs set ranat = ranat - interval '2 days' where source = 'server'"
     " and (ranat at time zone 'Asia/Seoul')::date = (now() at time zone 'Asia/Seoul')::date - 1"),
]


def sql_checks(cur, since):
    """daily-check.sql 을 psql 변수 대신 자리표시자로 바꿔 그대로 돌린다."""
    text = SQL_FILE.read_text()
    text = re.sub(r"^\s*--.*$", "", text, flags=re.M)          # 주석 줄 빼기
    text = re.sub(r":'(\w+)'", r"%(\1)s", text)                 # :'since' -> %(since)s
    cur.execute(text, {"since": since, "n_terms": str(N_TERMS), "max_new_failures": str(MAX_NEW_FAILURES)})
    return [row[0] for row in cur.fetchall()]


def main():
    different = 0
    with connect() as conn:
        with conn.cursor() as cur:
            # 이번에 넣은 시각: pyref 의 runs 중 진짜 표에는 없는(진짜 표의 마지막 실행보다 뒤인) 첫 행
            cur.execute(
                "select min(ranat) from pyref.runs"
                " where ranat > (select coalesce(max(ranat), '-infinity') from public.runs)"
            )
            since = cur.fetchone()[0]
        if since is None:
            print("pyref 에 새로 넣은 실행이 없다. parallel_run.sh 를 먼저 돌린다")
            return 1
        since = since.isoformat()
        print(f"== 검사 비교 (데이터: {SCHEMA}, 이번 실행 시작 {since}) ==")

        for name, breaker in SCENARIOS:
            with conn.transaction(force_rollback=True), conn.cursor() as cur:
                cur.execute(f"set local search_path to {SCHEMA}")
                if breaker:
                    cur.execute(breaker, {"since": since})
                sql_lines = sorted(sql_checks(cur, since))
                py_lines = sorted(run_checks(conn, SCHEMA, SOURCE, since))

            same = sql_lines == py_lines
            if not same:
                different += 1
            print(f"-- {name}: 기준 {len(sql_lines)}줄 / Python {len(py_lines)}줄 -> {'같음' if same else '다름'}")
            for line in py_lines:
                print("     ", line)
            if not same:
                for line in sql_lines:
                    print("     기준:", line)

    if different:
        print(f"== 다른 상황 {different}개 ==")
        return 1
    print(f"== {len(SCENARIOS)}가지 상황 전부 같음 (고장 낸 것은 전부 되돌림) ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
