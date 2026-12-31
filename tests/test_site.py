"""pull_site.py: 가짜 D1(sqlite)을 두고 실제 PostgreSQL 에 가져와 본다."""
import json
import os
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
D1 = """
CREATE TABLE reports (id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')), kind TEXT, episode INTEGER, body TEXT);
CREATE TABLE events (id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), visit TEXT, n INTEGER, event TEXT, target TEXT, sec INTEGER, UNIQUE (visit, n));
CREATE TABLE searches (id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), visit TEXT, n INTEGER, q TEXT, hits INTEGER, UNIQUE (visit, n));
"""


@pytest.fixture
def site(home, admin):
    db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(D1)
    alerts, broken = [], []

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if self.path == "/hook":
                alerts.append(body["content"])
                return self.reply(204, None)
            if broken:
                return self.reply(broken.pop(0), {"success": False, "errors": [{"code": 7500, "message": "x"}], "result": None})
            if self.path != "/accounts/acc/d1/database/d1id/query" or self.headers["authorization"] != "Bearer tok":
                return self.reply(403, {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]})
            assert body["sql"].startswith("SELECT ")
            rows = [dict(r) for r in db.execute(body["sql"])]
            self.reply(200, {"success": True, "errors": [], "result": [{"success": True, "results": rows}]})

        def reply(self, code, obj):
            self.send_response(code)
            self.end_headers()
            if obj is not None:
                self.wfile.write(json.dumps(obj).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    admin.execute("drop schema if exists site cascade")
    for _ in range(2):                       # 두 번 돌려도 같아야 한다
        admin.execute((ROOT / "sql" / "11-site-logs.sql").read_text(encoding="utf-8"))
    live = home / "podcast" / "py"
    (live / "site.env").write_text("CF_ACCOUNT_ID=acc\nCF_D1_ID=d1id\nCF_API_TOKEN=tok\n")
    with open(live / ".env", "a") as env:
        env.write(f"DISCORD_WEBHOOK={url}/hook\n")

    class Site:
        pass

    s = Site()
    s.db, s.alerts, s.broken, s.live = db, alerts, broken, live

    def run(page=None):
        code = "import sys, pull_site, run_daily; pull_site.RETRY_WAIT = 0\n"
        code += f"pull_site.PAGE = {page}\n" if page else ""
        done = subprocess.run([sys.executable, "-c", code + "sys.exit(pull_site.main())"], cwd=live,
                              env={**os.environ, "SITE_API": url}, capture_output=True, text=True)
        assert "Traceback" not in done.stderr, done.stderr
        return done.returncode, done.stdout

    s.run = run
    s.count = lambda t: admin.execute(f"select count(*) from site.{t}").fetchone()[0]
    yield s
    server.shutdown()


def visit(db, name, steps):
    for n, step in enumerate(steps, 1):
        if step[0] == "search":
            db.execute("insert into searches (visit, n, q, hits) values (?,?,?,?)", (name, n, *step[1:]))
        else:
            db.execute("insert into events (visit, n, event, target, sec) values (?,?,?,?,?)", (name, n, *step))


def test_empty_is_ok_and_recorded(site):
    code, out = site.run()
    assert code == 0 and "== 합격 ==" in out
    assert site.count("pulls") == 3 and not site.alerts


def test_copies_new_rows_once(site, admin):
    visit(site.db, "aaaaaaaaaa", [("visit", "new", None), ("search", "러닝 '; --", 9), ("play", "1000802240721", 667)])
    site.db.execute("insert into reports (kind, body) values ('miss', '양자컴퓨터')")
    assert site.run()[0] == 0
    visit(site.db, "bbbbbbbbbb", [("visit", "same", None), ("search", "번아웃", 0)])
    assert site.run()[0] == 0 and site.run()[0] == 0
    steps = admin.execute("select visit, n, what from (select visit, n, event what from site.events union all"
                          " select visit, n, q from site.searches) s order by 1, 2").fetchall()
    assert steps == [("aaaaaaaaaa", 1, "visit"), ("aaaaaaaaaa", 2, "러닝 '; --"), ("aaaaaaaaaa", 3, "play"),
                     ("bbbbbbbbbb", 1, "visit"), ("bbbbbbbbbb", 2, "번아웃")]
    ours = admin.execute("select to_char(at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') from site.events order by id").fetchall()
    assert [r[0] for r in ours] == [r[0] for r in site.db.execute("select at from events order by id")]
    assert [r[0] for r in admin.execute("select new_rows from site.pulls where tbl = 'events' order by id")] == [2, 1, 0]
    assert not site.alerts


@pytest.mark.parametrize("rows", [6, 7])
def test_many_pages(site, rows):
    for i in range(rows):
        visit(site.db, f"v{i:09d}", [("visit", "new", None)])
    assert site.run(page=3)[0] == 0
    assert site.count("events") == rows


def test_reused_number_is_not_lost_silently(site):
    visit(site.db, "aaaaaaaaaa", [("visit", "new", None), ("open", "love", None)])
    assert site.run()[0] == 0
    site.db.execute("delete from events where id = 2")      # 맨 끝을 지우면 다음 줄이 같은 번호 2 를 쓴다
    visit(site.db, "bbbbbbbbbb", [("visit", "new", None), ("open", "will", None)])
    code, out = site.run()
    assert code == 1 and "번호 2" in out and site.count("events") == 2
    assert len(site.alerts) == 1 and site.alerts[0].startswith("[podcast-site] 문제 1건")


def test_deleted_in_the_middle(site):
    visit(site.db, "aaaaaaaaaa", [("visit", "new", None), ("open", "love", None), ("open", "will", None)])
    assert site.run()[0] == 0
    site.db.execute("delete from events where id = 2")
    code, out = site.run()
    assert code == 1 and "서버 3 / 원본 2" in out


def test_one_bad_table_does_not_stop_others(site, admin):
    site.db.execute("insert into searches (visit, n, q, hits) values ('aaaaaaaaaa', 1, null, 0)")
    site.db.execute("insert into reports (kind, body) values ('note', '메모')")
    code, out = site.run()
    assert code == 1 and "searches: null value" in out
    assert site.count("searches") == 0 and site.count("reports") == 1
    assert admin.execute("select problem is not null from site.pulls where tbl = 'searches'").fetchone()[0]


def test_retry_then_ok(site):
    site.broken += [500, 502]
    assert site.run()[0] == 0


def test_wrong_token(site):
    (site.live / "site.env").write_text("CF_ACCOUNT_ID=acc\nCF_D1_ID=d1id\nCF_API_TOKEN=secret-wrong\n")
    code, out = site.run()
    assert code == 1 and "HTTP 403" in out and "secret-wrong" not in out + "".join(site.alerts)


def test_no_settings_file(site):
    (site.live / "site.env").unlink()
    code, _ = site.run()
    assert code == 1 and len(site.alerts) == 1


def test_lost_steps_is_a_note(site):
    site.db.execute("insert into events (at, visit, n, event, target) values ('2026-12-30T00:00:00.000Z', 'aaaaaaaaaa', 1, 'visit', 'new')")
    site.db.execute("insert into events (at, visit, n, event, target) values ('2026-12-30T00:00:09.000Z', 'aaaaaaaaaa', 3, 'open', 'love')")
    code, out = site.run()
    assert code == 0 and "빠진 방문 1개" in out and not site.alerts


def test_account_cannot_change_or_delete(site, admin):
    for table in ("events", "searches", "reports", "pulls"):
        rights = [admin.execute("select has_table_privilege('podcast_py', %s, %s)", (f"site.{table}", r)).fetchone()[0]
                  for r in ("select", "insert", "update", "delete", "truncate")]
        assert rights == [True, True, False, False, False]
