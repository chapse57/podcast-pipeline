"""parallel_check.py: Python 넣기(py)와 collect.sql 넣기(pyref)를 비교하기 위한 도구.

    prepare         : py 와 pyref 에 진짜 표와 같은 모양의 빈 표를 준비한다
    prepare --seed  : 위와 같고, 진짜 표의 지금 내용을 양쪽에 똑같이 복사해 둔다 (실제 운영과 같은 출발점)
    compare         : 두 자리의 표를 비교한다 (시각 칸과 출처 칸은 빼고)
"""
import sys

from load_raw import connect

# 표마다 비교할 칸. 넣은 시각(savedat, ranat, failedat, fetched_at)과 출처(source, src)는 뺀다.
TABLES = {
    "shows": "trackid, title, host, genre, episodes, rssurl, appleurl, searchterm",
    "failures": "searchterm, errortype, errormessage, requesturl, trackid",
    "runs": "term, found, inserted, status",
    "show_snapshots": "snap_date, term, trackid, pos, episodes, release_date, title",
}
SCHEMAS = ["py", "pyref"]


def prepare(conn, seed):
    with conn.transaction(), conn.cursor() as cur:
        for schema in SCHEMAS:
            for table in TABLES:
                cur.execute(
                    f"create table if not exists {schema}.{table}"
                    f" (like public.{table} including all)"
                )
                cur.execute(f"truncate {schema}.{table}")
                if seed:
                    cur.execute(f"insert into {schema}.{table} select * from public.{table}")

        if seed:
            counts = []
            for table in TABLES:
                cur.execute(f"select count(*) from py.{table}")
                counts.append(f"{table} {cur.fetchone()[0]}")
            print("  진짜 표 내용을 복사해 둠 (py, pyref 같음):", ", ".join(counts))
        else:
            print("  빈 표 준비됨: py, pyref 각 4개")
    return 0


def compare(conn):
    different = 0
    with conn.cursor() as cur:
        for table, columns in TABLES.items():
            counts = []
            for schema in SCHEMAS:
                cur.execute(f"select count(*) from {schema}.{table}")
                counts.append(cur.fetchone()[0])

            # except all: 같은 행이 몇 번 있는지까지 맞아야 같다고 본다
            cur.execute(
                f"(select 'python만' as side, {columns} from"
                f"   (select {columns} from py.{table} except all select {columns} from pyref.{table}) a)"
                f" union all"
                f" (select '기준만', {columns} from"
                f"   (select {columns} from pyref.{table} except all select {columns} from py.{table}) b)"
            )
            rows = cur.fetchall()

            same = not rows and counts[0] == counts[1]
            print(f"  {table}: python {counts[0]}행 / 기준 {counts[1]}행 / 다른 행 {len(rows)}"
                  + (" -> 같음" if same else " -> 다름"))
            if not same:
                different += 1
                for row in rows[:6]:
                    print("    ", row)

    if different:
        print(f"== 다른 표 {different}개 ==")
        return 1
    print("== 표 4개 전부 같음 ==")
    return 0


def main():
    args = sys.argv[1:]
    if args == ["prepare"] or args == ["prepare", "--seed"]:
        with connect() as conn:
            return prepare(conn, seed=len(args) == 2)
    if args == ["compare"]:
        with connect() as conn:
            return compare(conn)
    print("사용: parallel_check.py prepare [--seed] | compare")
    return 1


if __name__ == "__main__":
    sys.exit(main())
