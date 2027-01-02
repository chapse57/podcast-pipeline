"""build_dashboard.py: DB 에서 대시보드에 쓸 숫자를 뽑아 data.json 하나로 쓴다. 읽기만 한다.

화면(dashboard/index.html, app.js)은 이 파일만 읽어서 그린다. DB 는 서버 안에서만 열려 있으므로
웹 페이지가 DB 에 직접 붙지 않고, 서버가 만든 이 파일을 공개된 곳에 올린다.
    사용: ~/podcast/py/venv/bin/python ~/podcast/py/build_dashboard.py <data.json 경로>
끝날 때 0 = 썼음, 1 = 실패.
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

ENV_FILE = Path.home() / "podcast" / "py" / ".env"
KST = ZoneInfo("Asia/Seoul")
TOP_GROWTH = 10      # 에피소드가 가장 많이 늘어난 채널 몇 개를 보여 줄지
RECENT_RUNS = 14     # 최근 실행 몇 번을 보여 줄지 (하루 2번 x 7일)
RANK_DAYS = 7        # 순위 변화를 며칠 전과 비교할지
TIMER_TIMES = ("08:30", "20:30")  # systemd 타이머가 도는 시각 (KST)
TIMER_MINUTES = 5    # 타이머 시각부터 이 분 안에 기록되면 타이머 실행. 받는 데 1분쯤 걸려 기록은 08:31에 남는다
BATCH_GAP = timedelta(seconds=60)  # 앞 검색어와 이보다 벌어지면 다른 실행으로 본다
from load_raw import TERMS as NOW_TERMS
FIRST_TERMS = {"running", "politics", "true crime", "startup"}                                            # 2026-12-13 전
SECOND_TERMS = FIRST_TERMS | {"relationship advice", "self improvement", "productivity", "comedy"}       # 2027-01-02 전
TERM_SETS = (FIRST_TERMS, SECOND_TERMS, set(NOW_TERMS))  # 검색어를 바꿀 때 지금까지 쓰던 묶음을 여기 남긴다. 빼면 지난 실행이 "일부만"이 된다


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
    conn = psycopg.connect(
        host="127.0.0.1",
        port=5432,
        user=env["PY_DB_USER"],
        password=env["PY_DB_PASSWORD"],
        dbname="podcast",
        connect_timeout=10,
    )
    conn.read_only = True  # 이 스크립트는 읽기만 한다. 실수로 쓰려 하면 DB 가 거부한다
    return conn


def kst(ts):
    return ts.astimezone(KST).strftime("%Y-%m-%d %H:%M") if ts else None


def by_timer(at):
    """"2027-01-02 08:31" 이 타이머 시각부터 TIMER_MINUTES 분 안인가."""
    minute = int(at[-5:-3]) * 60 + int(at[-2:])
    return any(0 <= minute - (int(t[:2]) * 60 + int(t[3:])) < TIMER_MINUTES for t in TIMER_TIMES)


def build(cur):
    # 1. 실행 기록: 서버가 직접 돈 것(server: bash, python)만. 이어서 들어간 검색어 묶음을 실행 1번으로 본다.
    #    "같은 분"으로 묶으면 20:31:59 에 시작한 실행이 둘로 갈라진다
    cur.execute("""
        select ranat, source, term, found, inserted, status
          from runs
         where source in ('server', 'python')
         order by ranat, term
    """)
    batches, last = [], None
    for ranat, source, term, found, inserted, status in cur.fetchall():
        b = batches[-1] if batches else None
        if b is None or b["source"] != source or term in b["terms"] or ranat - last > BATCH_GAP:
            b = {"at": kst(ranat), "source": source, "terms": {}}
            batches.append(b)
        b["terms"][term] = {"found": found, "inserted": inserted, "status": status}
        last = ranat
    ordered = batches[::-1]
    for b in ordered:
        b["complete"] = set(b["terms"]) in TERM_SETS  # 손으로 검색어 일부만 돌린 시험은 False
        b["ok"] = b["complete"] and all(t["status"] == "ok" for t in b["terms"].values())
        b["timer"] = by_timer(b["at"])  # 08:30·20:30 무렵이 아니면 사람이 손으로 돌린 실행
    # 연속 합격은 타이머가 혼자 돈 실행만 센다. 손으로 돌린 실행까지 세면 숫자가 부풀려진다
    streak = 0
    for b in ordered:
        if not b["timer"]:
            continue
        if not b["ok"]:
            break
        streak += 1

    # 2. 채널별 날짜별 에피소드 수 (같은 채널이 여러 검색어에 나오면 그날 값 중 큰 것)
    cur.execute("""
        select n.trackid, s.title, s.searchterm, n.snap_date, max(n.episodes)
          from show_snapshots n
          join shows s on s.trackid = n.trackid
         where n.episodes is not null
         group by n.trackid, s.title, s.searchterm, n.snap_date
         order by n.trackid, n.snap_date
    """)
    series = {}
    for trackid, title, term, day, episodes in cur.fetchall():
        c = series.setdefault(trackid, {"id": str(trackid), "title": title, "term": term, "points": []})
        c["points"].append({"date": day.isoformat(), "episodes": episodes})
    for c in series.values():
        first, last = c["points"][0], c["points"][-1]
        c["added"] = last["episodes"] - first["episodes"]
        c["since"] = first["date"]
    growth = sorted(series.values(), key=lambda c: (-c["added"], c["title"]))[:TOP_GROWTH]

    # 3. 검색어별 순위: 가장 최근 날의 상위 10개와, 그 RANK_DAYS 전(없으면 순위가 있는 가장 이른 날)의 순위
    cur.execute("""
        select term, snap_date, trackid, pos, title
          from show_snapshots
         where pos is not null and src <> 'first-seen'
         order by term, snap_date, pos
    """)
    by_term = {}
    for term, day, trackid, pos, title in cur.fetchall():
        by_term.setdefault(term, {}).setdefault(day, {})[trackid] = (pos, title)
    ranks = []
    for term in sorted(by_term):
        days = sorted(by_term[term])
        latest = days[-1]
        target = latest.toordinal() - RANK_DAYS
        base = next((d for d in days if d.toordinal() >= target), days[0])
        rows = []
        for trackid, (pos, title) in sorted(by_term[term][latest].items(), key=lambda kv: kv[1][0]):
            before = by_term[term][base].get(trackid)
            rows.append({"pos": pos, "title": title, "before": before[0] if before else None})
        ranks.append({"term": term, "date": latest.isoformat(), "base": base.isoformat(), "rows": rows[:10]})

    # 4. 요약 숫자
    cur.execute("select count(*) from shows")
    channels = cur.fetchone()[0]
    cur.execute("select count(*), min(snap_date), max(snap_date) from show_snapshots")
    snap_rows, first_day, last_day = cur.fetchone()

    return {
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "summary": {
            "channels": channels,
            "snapshot_rows": snap_rows,
            "first_day": first_day.isoformat() if first_day else None,
            "last_day": last_day.isoformat() if last_day else None,
            "last_run": ordered[0]["at"] if ordered else None,
            "last_run_ok": ordered[0]["ok"] if ordered else None,
            "streak": streak,
            "timer_runs": sum(1 for b in ordered if b["timer"]),
        },
        "runs": ordered[:RECENT_RUNS],
        "growth": growth,
        "series": sorted(series.values(), key=lambda c: c["title"]),
        "ranks": ranks,
    }


def main():
    if len(sys.argv) != 2:
        print("사용: build_dashboard.py <data.json 경로>")
        return 1
    out = Path(sys.argv[1])
    try:
        with connect() as conn, conn.cursor() as cur:
            data = build(cur)
    except psycopg.Error as error:
        print("DB 읽기 실패:", str(error).strip())
        return 1
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(out)  # 다 쓴 다음에 바꿔치기: 반쯤 쓴 파일이 올라가는 일이 없게
    s = data["summary"]
    print(f"썼음: {out} (채널 {s['channels']}, 실행 {len(data['runs'])}, 연속 합격 {s['streak']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
