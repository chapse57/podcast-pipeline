"""smoke.py: 어떤 폴더의 코드가 실제 DB 에서 도는지 확인한다. 흔적은 남기지 않는다.

배포 전(옆 폴더)과 배포 뒤(운영 폴더)에 같은 것을 돌린다. GitHub 의 자동 시험도 이 파일을 쓴다.
    사용: venv/bin/python smoke.py --code <코드 폴더> [--raw <원본 폴더들이 있는 곳>]
하는 일
  1. 코드 폴더의 .py 를 전부 문법 확인
  2. 서버가 마지막으로 받은 원본 JSON 을 연습용 자리(py 스키마)에 넣고 검사 8개를 돌린 뒤 전부 되돌린다
  3. 대시보드 숫자를 진짜 표에서 읽기 전용으로 만들어 본다
  4. 레포에 없고 운영 폴더에만 있는 스크립트가 쓰는 이름이 새 코드에도 있는지 본다
끝날 때 0 = 통과, 1 = 문제 있음.
"""
import argparse
import ast
import importlib
import json
import os
import sys
from pathlib import Path

os.environ["PODCAST_SCHEMA"] = "py"      # 진짜 표(public)에는 절대 넣지 않는다
sys.dont_write_bytecode = True
TABLES = ["shows", "failures", "runs", "show_snapshots"]


def latest_raw(raw_root):
    """원본이 들어 있는 가장 최근 실행 폴더."""
    for folder in sorted((p for p in raw_root.iterdir() if p.is_dir()), reverse=True):
        if any(folder.glob("*.json")):
            return folder
    raise SystemExit(f"원본 폴더가 비어 있다: {raw_root}")


def check_syntax(code):
    files = sorted(code.glob("*.py"))
    if not files:
        raise SystemExit(f"코드가 없다: {code}")
    for path in files:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    print(f"  문법: {len(files)}개 파일")


def check_load(raw):
    load_raw = importlib.import_module("load_raw")
    check_run = importlib.import_module("check_run")
    importlib.import_module("run_daily")      # 불러오기만 한다. 실행하지 않는다
    if load_raw.SCHEMA != "py":
        raise SystemExit(f"연습용 자리가 아니다: {load_raw.SCHEMA}")

    with load_raw.connect() as conn, conn.transaction(force_rollback=True):
        with conn.cursor() as cur:
            for table in TABLES:
                cur.execute(f"create table if not exists py.{table} (like public.{table} including all)")
                cur.execute(f"truncate py.{table}")
            cur.execute("select now()")
            since = cur.fetchone()[0]
        done, skipped = 0, []
        for term in load_raw.TERMS:
            path = raw / (term.replace(" ", "-") + ".json")
            if not path.exists():
                skipped.append(term)      # 이번에 새로 넣은 검색어. 다음 수집에서 확인된다
                continue
            results = json.loads(path.read_bytes()).get("results") or []
            load_raw.load_term(conn, term, results)
            done += 1
        if not done:
            raise SystemExit("넣어 본 검색어가 0개다")
        problems = check_run.run_checks(conn, "py", load_raw.SOURCE, since, n_terms=done)
    real = [p for p in problems if not p.startswith("참고: ")]
    if real:
        raise SystemExit("검사에 걸림: " + " / ".join(real))
    print(f"  넣기와 검사: 검색어 {done}개 통과, 되돌림 (원본 {raw.name})")
    if skipped:
        print(f"  원본이 아직 없는 검색어: {', '.join(skipped)}")


def check_dashboard():
    build_dashboard = importlib.import_module("build_dashboard")
    with build_dashboard.connect() as conn, conn.cursor() as cur:
        data = build_dashboard.build(cur)
    json.dumps(data, ensure_ascii=False)
    print(f"  대시보드: 채널 {data['summary']['channels']}")


def check_others(code, live):
    """운영 폴더에만 있는 스크립트(예: collect_episodes.py)가 가져다 쓰는 이름이 새 코드에 있는지."""
    ours = {p.stem for p in code.glob("*.py")}
    missing = []
    for path in sorted(live.glob("*.py")):
        if path.stem in ours and code != live:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in ours:
                module = importlib.import_module(node.module)
                missing += [f"{path.name}: {node.module}.{a.name}" for a in node.names
                            if a.name != "*" and not hasattr(module, a.name)]
    if missing:
        raise SystemExit("없어진 이름을 쓰는 스크립트: " + ", ".join(missing))
    print("  다른 스크립트가 쓰는 이름: 이상 없음")


def main():
    live = Path.home() / "podcast" / "py"
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--raw", type=Path, default=live / "raw")
    args = parser.parse_args()
    code = args.code.resolve()
    sys.path.insert(0, str(code))
    check_syntax(code)
    check_load(latest_raw(args.raw))
    check_dashboard()
    check_others(code, live.resolve())
    print("== 확인 통과 ==")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as error:      # 무슨 오류든 "통과 못 함"으로 끝낸다
        print(f"{type(error).__name__}: {str(error).strip().splitlines()[0] if str(error).strip() else ''}", file=sys.stderr)
        sys.exit(1)
