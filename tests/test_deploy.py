"""deploy.py: 가짜 GitHub(로컬 git)에 커밋을 올려 가며 배포, 거부, 되돌리기를 확인한다."""
import importlib.util
import subprocess
import sys

import pytest
from conftest import ROOT


def sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def server(home, tmp_path, monkeypatch):
    """원격 저장소 하나, 작업 사본 하나, deploy 모듈 하나."""
    work = tmp_path / "work"
    (work / "python").mkdir(parents=True)
    for path in (ROOT / "python").iterdir():
        if path.is_file():
            (work / "python" / path.name).write_bytes(path.read_bytes())
    (work / "README.md").write_text("x")
    sh(work, "init", "-q", "-b", "main")
    sh(work, "config", "user.email", "t@example.com")
    sh(work, "config", "user.name", "t")
    sh(work, "add", ".")
    sh(work, "commit", "-q", "-m", "first")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(remote)], check=True)
    sh(work, "remote", "add", "origin", str(remote))

    spec = importlib.util.spec_from_file_location("deploy_under_test", ROOT / "deploy" / "deploy.py")
    d = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d)
    d.REMOTE, d.PYTHON = str(remote), sys.executable
    d.sent, d.ci, d.busy_reason = [], "success", None
    monkeypatch.setattr(d, "notify", lambda text: d.sent.append(text))
    monkeypatch.setattr(d, "ci_result", lambda sha: d.ci)
    monkeypatch.setattr(d, "busy", lambda: d.busy_reason)
    d.BASE.mkdir(parents=True, exist_ok=True)

    def push(name, change, message="change"):
        path = work / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(change(path.read_text() if path.exists() else ""))
        sh(work, "add", ".")
        sh(work, "commit", "-q", "-m", message)
        sh(work, "push", "-q", "origin", "main")
        return sh(work, "rev-parse", "HEAD")

    d.push = push
    assert d.adopt() == 0
    d.before = {p.name: p.read_bytes() for p in d.LIVE.glob("*.py")}
    return d


def live_code(d):
    return {p.name: p.read_bytes() for p in d.LIVE.glob("*.py")}


def test_nothing_new(server):
    assert server.deploy() == 0 and not server.sent


def test_good_commit_is_deployed(server):
    sha = server.push("python/run_daily.py", lambda t: t + "\n# 새 줄\n")
    assert server.deploy() == 0
    assert server.load_state()["deployed"] == sha
    assert b"\xec\x83\x88 \xec\xa4\x84" in (server.LIVE / "run_daily.py").read_bytes()
    assert "run_daily.py" in server.sent[0]


def test_waits_for_ci(server):
    server.push("python/run_daily.py", lambda t: t + "\n#\n")
    server.ci = None
    assert server.deploy() == 0
    assert live_code(server) == server.before and not server.sent


def test_red_ci_is_refused_once(server):
    server.push("python/run_daily.py", lambda t: t + "\n#\n")
    server.ci = "failure"
    assert server.deploy() == 1
    assert server.deploy() == 0              # 같은 커밋으로 5분마다 알림을 보내지 않는다
    assert live_code(server) == server.before and len(server.sent) == 1


def test_waits_while_collecting(server):
    server.push("python/run_daily.py", lambda t: t + "\n#\n")
    server.busy_reason = "수집 시간대"
    assert server.deploy() == 0 and live_code(server) == server.before


def test_bad_code_never_touches_live(server):
    """자동 시험은 통과했다고 쳐도, 바꾸기 전 확인에서 걸린다."""
    server.push("python/load_raw.py", lambda t: t.replace('show.get("feedUrl")', 'show.get("feedURL")'))
    assert server.deploy() == 1
    assert live_code(server) == server.before
    assert "바꾸기 전 확인 실패" in server.sent[0] and "failures 급증" in server.sent[0]


def test_hand_edit_on_server_is_not_overwritten(server):
    target = server.LIVE / "check_run.py"
    target.write_text(target.read_text() + "\n# 서버에서 고침\n")
    server.push("python/run_daily.py", lambda t: t + "\n#\n")
    assert server.deploy() == 1
    assert "서버에서 고침" in target.read_text() and "check_run.py" in server.sent[0]


def test_failure_after_swap_rolls_back(server, monkeypatch):
    """바꾸기 전에는 멀쩡하고 바꾼 뒤에만 실패하는 경우: 이전 코드로 돌아와야 한다."""
    real, seen = server.smoke, []

    def flaky(code):
        seen.append(code)
        return "바꾼 뒤에만 나는 오류" if len(seen) == 2 else real(code)

    monkeypatch.setattr(server, "smoke", flaky)
    server.push("python/new_module.py", lambda t: "x = 1\n")
    assert server.deploy() == 1
    assert live_code(server) == server.before          # 새로 생긴 파일도 치운다
    assert "되돌렸고 정상" in server.sent[0] and len(seen) == 3


def test_rehearsal_breaks_and_restores(server):
    assert server.rehearse() == 0
    assert live_code(server) == server.before and "연습 성공" in server.sent[0]


def test_sql_is_left_to_a_person(server):
    server.push("sql/10-new.sql", lambda t: "select 1;\n")
    assert server.deploy() == 0
    assert "손으로 반영할 것: sql/10-new.sql" in server.sent[0]


def test_adopt_refuses_when_live_differs(server):
    (server.LIVE / "run_daily.py").write_text("# 다름\n")
    server.STATE.unlink()
    assert server.adopt() == 1 and not server.STATE.exists()


@pytest.fixture
def web():
    """GitHub 과 디스코드를 흉내 내는 로컬 서버."""
    import http.server
    import json
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        runs, posts = [], []

        def do_GET(self):
            body = json.dumps({"total_count": len(self.runs), "check_runs": self.runs}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["content"])
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    Handler.runs, Handler.posts = [], []
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{httpd.server_port}"
    yield Handler
    httpd.shutdown()


def fresh(web):
    spec = importlib.util.spec_from_file_location("deploy_real", ROOT / "deploy" / "deploy.py")
    d = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d)
    d.API = web.url
    return d


@pytest.mark.parametrize("runs, expect", [
    ([], None),
    ([("tests", "in_progress", None)], None),
    ([("tests", "completed", "success")], "success"),
    ([("tests", "completed", "failure")], "failure"),
    ([("tests", "completed", "cancelled")], "failure"),
    ([("other", "completed", "success")], None),       # 다른 작업이 초록이어도 우리 시험이 아니다
])
def test_ci_result(home, web, runs, expect):
    web.runs = [{"name": n, "status": s, "conclusion": c} for n, s, c in runs]
    assert fresh(web).ci_result("abc") == expect


def test_notify_reaches_webhook_and_survives_outage(home, web, capsys):
    d = fresh(web)
    env = home / "podcast" / "py" / ".env"
    env.write_text(env.read_text() + f"DISCORD_WEBHOOK={web.url}/hook\n")
    d.notify("시험")
    assert "시험" in web.posts[0]
    env.write_text("DISCORD_WEBHOOK=http://127.0.0.1:9/hook\n")
    d.notify("시험")                                     # 알림이 안 가도 멈추지 않는다
    assert "알림 보내기 실패" in capsys.readouterr().out


@pytest.mark.parametrize("now, quiet", [("08:30", True), ("09:00", True), ("20:45", True), ("17:40", False), ("20:50", False)])
def test_quiet_hours(home, web, monkeypatch, now, quiet):
    d = fresh(web)

    class Clock:
        @staticmethod
        def now(tz):
            import datetime
            return datetime.datetime.fromisoformat(f"2026-12-16T{now}:00")

    monkeypatch.setattr(d, "datetime", Clock)
    monkeypatch.setattr(d.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "inactive\n"})())
    assert bool(d.busy()) == quiet
