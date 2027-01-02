"""시험 준비: 빈 PostgreSQL 에 레포의 SQL 그대로 표와 계정을 만들고, 가짜 홈 폴더를 차린다.

TEST_ADMIN_DSN: 관리자 접속 주소. 운영 코드가 127.0.0.1:5432/podcast 로 고정돼 있어 시험 DB 도 거기 있어야 한다.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
TERMS = ["running", "politics", "true crime", "startup", "relationship advice",
         "self improvement", "productivity", "comedy",
         "food", "film", "video games", "science", "history", "travel",
         "parenting", "personal finance", "mma", "health", "psychology", "technology"]


def fake_results(term, n=10):
    base = (TERMS.index(term) + 1) * 1000
    return [{"trackId": base + i, "trackName": f"{term} {i}", "artistName": "host", "primaryGenreName": "g",
             "trackCount": 10 + i, "feedUrl": f"https://example.com/{base + i}.xml",
             "trackViewUrl": f"https://example.com/{base + i}", "releaseDate": "2026-12-01T00:00:00Z"}
            for i in range(n)]


def write_raw(folder, counts=None):
    folder.mkdir(parents=True, exist_ok=True)
    for term in TERMS:
        rows = fake_results(term, (counts or {}).get(term, 10))
        (folder / (term.replace(" ", "-") + ".json")).write_text(
            json.dumps({"resultCount": len(rows), "results": rows}))


@pytest.fixture(scope="session")
def admin():
    dsn = os.environ.get("TEST_ADMIN_DSN")
    if not dsn:
        pytest.fail("TEST_ADMIN_DSN 이 없다. DB 없이 건너뛰면 통과처럼 보이므로 실패로 둔다")
    conn = psycopg.connect(dsn, autocommit=True)
    sql = {p.name[:2]: p.read_text(encoding="utf-8") for p in (ROOT / "sql").glob("0*.sql")}
    conn.execute("drop schema if exists py cascade")
    conn.execute("drop view if exists show_current")
    conn.execute("drop table if exists shows, runs, failures, show_snapshots cascade")
    for text in (sql["03"], sql["06"]):      # 표 정의만 쓴다 (옛 시트 적재 부분은 빼고)
        for block in re.findall(r"^CREATE TABLE.*?^\);", text, flags=re.S | re.M):
            conn.execute(block)
    conn.execute(sql["09"])
    role = sql["07"].replace(":'pw'", "'test-only'")
    conn.execute(role)
    conn.execute(sql["08"])
    yield conn
    conn.close()


@pytest.fixture
def home(tmp_path, admin, monkeypatch):
    """가짜 홈: ~/podcast/py 에 레포의 코드, 비밀번호 파일, 원본 한 벌. 진짜 표에도 한 번 넣어 둔다."""
    live = tmp_path / "podcast" / "py"
    live.mkdir(parents=True)
    for path in (ROOT / "python").iterdir():
        if path.is_file():
            shutil.copy2(path, live / path.name)
    (live / ".env").write_text("PY_DB_USER=podcast_py\nPY_DB_PASSWORD=test-only\n")
    write_raw(live / "raw" / "20261201T000000Z")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PODCAST_SCHEMA", raising=False)
    admin.execute("truncate shows, runs, failures, show_snapshots")
    import subprocess
    subprocess.run([sys.executable, str(live / "load_raw.py"), str(live / "raw" / "20261201T000000Z")],
                   env={**os.environ, "PODCAST_SCHEMA": "public"}, check=True, capture_output=True)
    return tmp_path


@pytest.fixture
def counts(admin):
    def read():
        out = {}
        for schema in ("public", "py"):
            for table in ("shows", "runs", "failures", "show_snapshots"):
                name = f"{schema}.{table}"
                if admin.execute("select to_regclass(%s)", (name,)).fetchone()[0]:
                    out[name] = admin.execute(f"select count(*) from {name}").fetchone()[0]
        return {k: v for k, v in out.items() if v}
    return read
