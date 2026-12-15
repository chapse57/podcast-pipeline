"""check_run.py: 방금 끝난 실행을 검사한다. daily-check.sql 과 같은 검사를 Python 으로 한다.

문제 하나에 한 줄을 돌려준다. 빈 목록이면 합격. 읽기만 한다.
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/check_run.py <스키마> <출처> <since>
      예: ... check_run.py py python 2026-12-09T11:30:00Z
"""
import sys
from datetime import timedelta

from load_raw import TERMS, connect

N_TERMS = len(TERMS)  # load_raw.py 의 검색어 수를 따라간다
MAX_NEW_FAILURES = 5


def run_checks(conn, schema, source, since, n_terms=N_TERMS, max_new_failures=MAX_NEW_FAILURES):
    problems = []
    with conn.cursor() as cur:
        # 이번 실행 기록: 이 출처가 since 이후에 남긴 runs
        cur.execute(
            f"select term, found, inserted, status, ranat from {schema}.runs"
            " where source = %s and ranat >= %s::timestamptz",
            (source, since),
        )
        this_run = cur.fetchall()

        cur.execute("select (now() at time zone 'Asia/Seoul')::date")
        today = cur.fetchone()[0]

        # 1. 빠짐: 검색어 수만큼 기록이 남았나
        if len(this_run) != n_terms:
            problems.append(f"빠짐: 이번 실행 기록 {len(this_run)}건 ({n_terms}건이어야 함)")

        # 2. 빠짐: 어제 실행이 하나도 없었나 (어제보다 앞선 실행이 있을 때만 = 모으기 시작한 다음 날부터)
        cur.execute(
            f"select distinct (ranat at time zone 'Asia/Seoul')::date from {schema}.runs where source = %s",
            (source,),
        )
        run_days = {row[0] for row in cur.fetchall()}
        yesterday = today - timedelta(days=1)
        if any(day < yesterday for day in run_days) and yesterday not in run_days:
            problems.append(f"빠짐: 어제({yesterday:%m-%d}) 서버 실행 0건")

        # 3. 실패: ok 가 아닌 실행
        for term, found, inserted, status, ranat in this_run:
            if status != "ok":
                problems.append(f"실패: {term} status={status}")

        # 4. 숫자 불일치: 넣었다고 적은 수 = 실제로 들어간 행 수
        cur.execute(f"select count(*) from {schema}.shows where savedat >= %s::timestamptz", (since,))
        new_shows = cur.fetchone()[0]
        inserted_sum = sum(row[2] for row in this_run)
        if inserted_sum != new_shows:
            problems.append(f"숫자 불일치: 기록상 inserted 합 {inserted_sum} / 실제 새 행 {new_shows}")

        # 5. 이상 신호: 이미 모아 둔 검색어인데 찾은 결과가 전부 새로 들어감 (중복 방지가 꺼진 모양)
        for term, found, inserted, status, ranat in this_run:
            if found > 0 and inserted == found:
                cur.execute(
                    f"select exists (select 1 from {schema}.shows"
                    " where searchterm = %s and savedat < %s - interval '1 hour')",
                    (term, ranat),
                )
                if cur.fetchone()[0]:
                    problems.append(f"이상 신호: {term} 찾은 {found}개가 전부 새로 들어감")

        # 6. 스냅샷 누락: 이번에 찾은 채널이 전부 스냅샷에 남았나
        cur.execute(
            f"select count(*) from {schema}.show_snapshots where fetched_at >= %s::timestamptz", (since,)
        )
        snapshots = cur.fetchone()[0]
        found_sum = sum(row[1] for row in this_run)
        if found_sum != snapshots:
            problems.append(f"스냅샷 누락: 찾은 {found_sum}개 / 스냅샷에 남은 {snapshots}행")

        # 7. failures 급증: RSS 칸을 못 읽으면 본 채널이 거의 전부 failures 로 간다. 평소는 0~1개
        cur.execute(f"select count(*) from {schema}.failures where failedat >= %s::timestamptz", (since,))
        new_failures = cur.fetchone()[0]
        if new_failures >= max_new_failures:
            problems.append(
                f"failures 급증: 이번 실행에서 {new_failures}개가 failures 로 감 (기준 {max_new_failures}개 이상)"
            )

        # 8. 결과 부족: 아이튠즈가 10개보다 적게 돌려줌
        #    0~4개는 받기 고장으로 보고 문제, 5~9개는 애플이 덜 준 것으로 보고 참고만
        #    (2026-12-14 self improvement 가 계속 9개라 매 실행 실패가 됨)
        for term, found, inserted, status, ranat in this_run:
            if found < 5:
                problems.append(f"결과 부족: {term} 찾은 {found}개 (5개 미만)")
            elif found < 10:
                problems.append(f"참고: {term} 찾은 {found}개 (10개 요청, 5개 이상이라 실패로 보지 않음)")

    return problems


def main():
    if len(sys.argv) != 4:
        print("사용: check_run.py <스키마> <출처> <since>")
        return 1
    schema, source, since = sys.argv[1:]
    with connect() as conn:
        problems = run_checks(conn, schema, source, since)
    for problem in problems:
        print(problem)
    real = [p for p in problems if not p.startswith("참고: ")]
    print("== 합격 ==" if not real else f"== 문제 {len(real)}건 ==")
    return 1 if real else 0


if __name__ == "__main__":
    sys.exit(main())
