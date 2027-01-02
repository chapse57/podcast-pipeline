"""build_dashboard.py: 검색어 수가 바뀌어도, 수집이 1분을 넘겨 걸려도 "타이머 실행 연속 합격"이 끊기지 않아야 한다."""
import json
import subprocess
import sys

import pytest
from conftest import TERMS

FIRST, SECOND = TERMS[:4], TERMS[:8]      # 12/13 전, 2027-01-02 전


@pytest.fixture
def board(home, admin):
    admin.execute("truncate runs")

    def run(at, terms, status="ok", step="0.1 seconds", source="python"):
        """at(KST)에 첫 검색어가 들어가고 step 마다 다음 검색어가 들어간 실행."""
        for i, term in enumerate(terms):
            admin.execute("insert into runs (ranat, term, found, inserted, status, source)"
                          " values (%s::timestamp at time zone 'Asia/Seoul' + %s * %s::interval, %s, 10, 0, %s, %s)",
                          (at, i, step, term, status, source))

    def build():
        live, out = home / "podcast" / "py", home / "data.json"
        subprocess.run([sys.executable, str(live / "build_dashboard.py"), str(out)], check=True, capture_output=True)
        return json.loads(out.read_text())

    run.build = build
    return run


def test_streak_survives_term_changes(board):
    board("2026-12-12 20:30:03", FIRST, source="server")
    board("2027-01-02 08:30:04", SECOND)
    board("2027-01-02 20:31:06", TERMS)
    data = board.build()
    assert data["summary"]["streak"] == 3 and data["summary"]["timer_runs"] == 3
    assert [r["ok"] for r in data["runs"]] == [True, True, True]


def test_run_crossing_a_minute_is_one_run(board):
    board("2027-01-02 20:31:59", TERMS)   # 2초 걸려서 20:32 로 넘어간다
    data = board.build()
    assert len(data["runs"]) == 1 and data["runs"][0]["ok"] and data["summary"]["streak"] == 1


def test_hand_run_and_partial_run_do_not_count(board):
    board("2027-01-02 20:31:05", TERMS)
    board("2027-01-02 21:10:00", TERMS)
    board("2027-01-02 21:20:00", TERMS[:3])
    data = board.build()
    assert data["summary"]["timer_runs"] == 1 and data["summary"]["streak"] == 1
    assert [(r["timer"], r["complete"]) for r in data["runs"]] == [(False, False), (False, True), (True, True)]


def test_failed_run_still_breaks_streak(board):
    board("2027-01-02 08:31:05", TERMS)
    board("2027-01-02 20:31:05", TERMS, status="no_results")
    assert board.build()["summary"]["streak"] == 0


def test_same_minute_runs_are_two_runs(board):
    board("2027-01-02 14:00:01", TERMS)
    board("2027-01-02 14:00:30", TERMS)
    assert len(board.build()["runs"]) == 2
