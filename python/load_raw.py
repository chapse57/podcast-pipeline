"""load_raw.py: 받아 둔 원본 폴더 하나를 DB 에 넣는다. 규칙은 collect.sql 과 같다.
다른 점 하나(12/16): 한 응답에 같은 채널이 두 번 오면 순위가 앞선 것만 쓰고 한 번만 센다.

넣는 곳은 환경 변수 PODCAST_SCHEMA 로 정한다: 기본값 py(연습용 자리, 비교 도구가 씀), 운영 타이머는 public(진짜 표). 두 값 말고는 바로 멈춘다.
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/load_raw.py <원본 폴더>
끝날 때 0 = 전부 들어감, 1 = 문제 있음.
"""
import json
import sys
from pathlib import Path

import psycopg

ENV_FILE = Path.home() / "podcast" / "py" / ".env"
import os
SCHEMA = os.environ.get("PODCAST_SCHEMA", "py")  # 기본은 연습 자리(py). 운영 타이머는 public
if SCHEMA not in ("py", "public"):
    raise SystemExit(f"PODCAST_SCHEMA는 py 또는 public만 됩니다: {SCHEMA}")
SOURCE = "python"
TERMS = [   # 검색어는 여기서만 정한다
    "running", "politics", "true crime", "startup",                          # 처음 4개
    "relationship advice", "self improvement", "productivity", "comedy",     # 2026-12-13
    "food", "film", "video games", "science", "history", "travel",           # 2027-01-02
    "parenting", "personal finance", "mma", "health", "psychology", "technology",
]


def read_env(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def connect():
    env = read_env(ENV_FILE)
    return psycopg.connect(
        host="127.0.0.1",
        port=5432,
        user=env["PY_DB_USER"],
        password=env["PY_DB_PASSWORD"],
        dbname="podcast",
        connect_timeout=10,
        autocommit=True,
    )


def as_text(value):
    """JSON 값을 DB 의 ->> 와 같은 글자로 바꾼다. 없는 값은 None (DB 에서는 NULL)."""
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value)


def first(show, *keys):
    """여러 칸 중 값이 있는 첫 칸. SQL 의 coalesce 와 같다."""
    for key in keys:
        if show.get(key) is not None:
            return as_text(show[key])
    return None


def load_term(conn, term, results):
    """검색어 하나를 한 묶음(트랜잭션)으로 넣는다. 하나라도 걸리면 이 검색어는 통째로 안 들어간다."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"select trackid from {SCHEMA}.failures where errortype = 'no_rss'")
        known_no_rss = {row[0] for row in cur.fetchall()}

        inserted = 0
        snapshots = {}
        for pos, show in enumerate(results, start=1):
            trackid = first(show, "trackId", "collectionId")
            title = first(show, "trackName", "collectionName")
            episodes = as_text(show.get("trackCount"))
            feed = (as_text(show.get("feedUrl")) or "").strip(" ")
            key = int(trackid) if trackid is not None else None

            # 같은 채널이 두 번 오면 순위가 앞선 것만 쓴다. 두 번 세면 "스냅샷 누락"이 잘못 울린다
            if key in snapshots:
                continue
            snapshots[key] = (term, trackid, pos, episodes, as_text(show.get("releaseDate")), title)

            if feed:
                # 이미 있는 채널은 건너뛴다 (trackid 고유 키)
                cur.execute(
                    f"insert into {SCHEMA}.shows"
                    " (trackid, title, host, genre, episodes, rssurl, appleurl, searchterm, savedat)"
                    " values (%s::bigint, %s, %s, %s, %s::integer, %s, %s, %s, now())"
                    " on conflict (trackid) do nothing",
                    (
                        trackid,
                        title,
                        as_text(show.get("artistName")),
                        as_text(show.get("primaryGenreName")),
                        episodes,
                        feed,
                        first(show, "trackViewUrl", "collectionViewUrl"),
                        term,
                    ),
                )
                inserted += cur.rowcount
            elif key is None or key not in known_no_rss:
                # RSS 주소가 없는 채널은 failures 에 한 번만 남긴다
                cur.execute(
                    f"insert into {SCHEMA}.failures"
                    " (failedat, searchterm, errortype, errormessage, requesturl, trackid)"
                    " values (now(), %s, 'no_rss', %s, null, %s::bigint)",
                    (term, "feedUrl empty: " + (title or "?"), trackid),
                )

        found = len(snapshots)
        status = "ok" if results else "no_results"
        cur.execute(
            f"insert into {SCHEMA}.runs (ranat, term, found, inserted, status, source)"
            " values (now(), %s, %s, %s, %s, %s)",
            (term, found, inserted, status, SOURCE),
        )

        for row in snapshots.values():
            # 같은 날 다시 돌리면 그날 행을 새 값으로 바꾼다 (하루에 한 행)
            cur.execute(
                f"insert into {SCHEMA}.show_snapshots"
                " (snap_date, term, trackid, pos, episodes, release_date, title, src, fetched_at)"
                " values ((now() at time zone 'Asia/Seoul')::date, %s, %s::bigint, %s,"
                " %s::integer, %s::timestamptz, %s, %s, now())"
                " on conflict (snap_date, term, trackid) do update set"
                " pos = excluded.pos, episodes = excluded.episodes,"
                " release_date = excluded.release_date, title = excluded.title,"
                " src = excluded.src, fetched_at = excluded.fetched_at",
                (*row, SOURCE),
            )

    return found, inserted, status


def main():
    if len(sys.argv) != 2:
        print("사용: load_raw.py <원본 폴더>")
        return 1
    raw_dir = Path(sys.argv[1])
    problems = []

    try:
        conn = connect()
    except psycopg.OperationalError as error:
        print("DB 접속 실패:", str(error).strip())
        return 1

    with conn:
        for term in TERMS:
            path = raw_dir / (term.replace(" ", "-") + ".json")
            try:
                results = json.loads(path.read_bytes()).get("results") or []
                if not isinstance(results, list):
                    raise ValueError("results 가 목록이 아니다")
                found, inserted, status = load_term(conn, term, results)
            except (OSError, ValueError, AttributeError, psycopg.Error) as error:
                problems.append(f"넣기 실패: {term} ({str(error).strip().splitlines()[0]})")
                continue
            print(f"  {term}: found {found} / inserted {inserted} / {status}")

    if problems:
        print("== 불합격 ==")
        for problem in problems:
            print("-", problem)
        return 1
    print("== 합격 ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
