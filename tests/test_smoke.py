"""smoke.py: 좋은 코드는 통과하고, 나쁜 코드는 걸리고, DB 에는 흔적이 없어야 한다."""
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, TERMS, write_raw

SMOKE = ROOT / "deploy" / "smoke.py"


def run(code):
    return subprocess.run([sys.executable, str(SMOKE), "--code", str(code)], capture_output=True, text=True)


def live(home):
    return home / "podcast" / "py"


def test_good_code_passes_and_leaves_nothing(home, counts):
    before = counts()
    done = run(live(home))
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"검색어 {len(TERMS)}개 통과" in done.stdout
    assert counts() == before and before["public.shows"] == 10 * len(TERMS)


def test_nine_results_is_only_a_note(home):
    write_raw(live(home) / "raw" / "20261202T000000Z", {"self improvement": 9})
    assert run(live(home)).returncode == 0


def test_new_term_without_raw_is_reported_not_failed(home):
    path = live(home) / "load_raw.py"
    path.write_text(path.read_text().replace('"technology",\n]', '"technology", "new term",\n]'))
    done = run(live(home))
    assert done.returncode == 0 and "원본이 아직 없는 검색어: new term" in done.stdout


@pytest.mark.parametrize("name, old, new, expect", [
    ("run_daily.py", "def main():", "def main(:", "SyntaxError"),
    ("load_raw.py", "import psycopg\n", "import psycopg_typo\n", "ModuleNotFoundError"),
    # RSS 칸 이름을 잘못 읽음: 채널이 전부 failures 로 간다
    ("load_raw.py", 'show.get("feedUrl")', 'show.get("feedURL")', "failures 급증"),
    # 스냅샷을 안 남김
    ("load_raw.py", "for row in snapshots.values():", "for row in []:", "스냅샷 누락"),
    ("build_dashboard.py", "from runs", "from runz", "UndefinedTable"),
])
def test_bad_code_is_caught(home, counts, name, old, new, expect):
    path = live(home) / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    before = counts()
    done = run(live(home))
    assert done.returncode != 0
    assert expect in done.stdout + done.stderr
    assert counts() == before


def test_script_only_on_server_still_works(home):
    """레포에 없는 collect_episodes.py 가 쓰는 함수를 지우면 걸려야 한다."""
    (live(home) / "only_on_server.py").write_text("from load_raw import connect, gone_function\n")
    done = run(ROOT / "python")
    assert done.returncode != 0 and "only_on_server.py: load_raw.gone_function" in done.stderr


def test_terms_match_fixture():
    assert all(f'"{t}"' in (ROOT / "python" / "load_raw.py").read_text() for t in TERMS)
