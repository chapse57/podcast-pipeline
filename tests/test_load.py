"""load_raw.py: 애플이 한 응답에 같은 채널을 두 번 보내도 한 번만 세고, 고장으로 잘못 알리지 않아야 한다."""
import json
import os
import subprocess
import sys

from conftest import ROOT, fake_results

SMOKE = ROOT / "deploy" / "smoke.py"


def write_duplicates(home):
    """running 응답 10개: 8개는 서로 다른 채널, 1개는 RSS 있는 채널 반복, 1개는 RSS 없는 채널 반복."""
    folder = home / "podcast" / "py" / "raw" / "20261202T000000Z"
    folder.mkdir(parents=True)
    old = home / "podcast" / "py" / "raw" / "20261201T000000Z"
    for path in old.glob("*.json"):
        (folder / path.name).write_bytes(path.read_bytes())
    rows = fake_results("running", 8)
    rows[7].pop("feedUrl")
    rows = rows[:1] + [dict(rows[0])] + rows[1:] + [dict(rows[7])]
    (folder / "running.json").write_text(json.dumps({"resultCount": len(rows), "results": rows}))
    return folder


def test_duplicate_channel_does_not_raise_false_alarm(home):
    write_duplicates(home)
    done = subprocess.run([sys.executable, str(SMOKE), "--code", str(home / "podcast" / "py")],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_duplicate_channel_is_counted_once(home, admin):
    folder = write_duplicates(home)
    admin.execute("truncate shows, runs, failures, show_snapshots")
    subprocess.run([sys.executable, str(home / "podcast" / "py" / "load_raw.py"), str(folder)],
                   env={**os.environ, "PODCAST_SCHEMA": "public"}, check=True, capture_output=True)
    run = admin.execute("select found, inserted, status from runs where term = 'running'").fetchone()
    assert run == (8, 7, "ok")
    assert admin.execute("select count(*) from failures where searchterm = 'running'").fetchone()[0] == 1
    # 순위는 애플이 준 자리 그대로. 반복된 채널은 앞선 순위만 남는다
    pos = admin.execute("select pos from show_snapshots where term = 'running' order by pos").fetchall()
    assert [p[0] for p in pos] == [1, 3, 4, 5, 6, 7, 8, 9]
