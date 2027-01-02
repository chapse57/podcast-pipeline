"""run_daily.py: 애플의 분당 한도(20번쯤)를 넘기지 않고, 애플이 멈춰 있어도 20분 제한 전에 끝나 알림까지 가야 한다."""
import importlib
import json
import sys

import pytest
from conftest import TERMS, fake_results


@pytest.fixture
def daily(home, admin, monkeypatch):
    """가짜 시계와 가짜 애플을 끼운 run_daily. 넣는 곳은 진짜 표 이름(public)이지만 시험 DB 다."""
    admin.execute("truncate shows, runs, failures, show_snapshots")
    monkeypatch.setenv("PODCAST_SCHEMA", "public")
    monkeypatch.syspath_prepend(str(home / "podcast" / "py"))
    names = ("load_raw", "check_run", "run_daily")
    for name in names:
        sys.modules.pop(name, None)
    d = importlib.import_module("run_daily")
    monkeypatch.setattr(sys, "argv", ["run_daily.py"])
    d.clock, d.calls, d.alerts, d.dead = 0.0, [], [], False

    def sleep(seconds):
        d.clock += seconds

    def urlopen(url, timeout):
        d.calls.append(d.clock)
        if d.dead:
            d.clock += timeout
            raise TimeoutError("timed out")
        term = d.urllib.parse.parse_qs(d.urllib.parse.urlparse(url).query)["term"][0]
        rows = fake_results(term)

        class Response:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"resultCount": 10, "results": rows}).encode()
        return Response()

    monkeypatch.setattr(d.time, "sleep", sleep)
    monkeypatch.setattr(d.time, "monotonic", lambda: d.clock)
    monkeypatch.setattr(d.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(d, "send_alert", lambda webhook, problems: d.alerts.append(problems))
    yield d
    for name in names:
        sys.modules.pop(name, None)


def test_first_run_with_new_terms_passes_within_limit(daily, admin):
    assert daily.main() == 0 and daily.alerts == []
    assert len(daily.calls) == len(TERMS)
    for start in daily.calls:             # 어느 1분을 잘라도 20번을 넘지 않는다
        assert sum(start <= t < start + 60 for t in daily.calls) <= 20
    assert admin.execute("select count(*) from runs").fetchone()[0] == len(TERMS)


def test_stops_and_alerts_before_systemd_kills_it(daily):
    daily.dead = True
    assert daily.main() == 1
    assert daily.clock < 15 * 60          # systemd 는 20분에 끊는다
    assert sum("받기 실패" in p for p in daily.alerts[0]) == len(TERMS)
