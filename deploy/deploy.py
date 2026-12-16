"""deploy.py: 자동 시험을 통과한 코드만 서버에 반영하고, 이상하면 이전 코드로 되돌린다.

systemd 타이머가 5분마다 jinnu 계정으로 부른다. 서버가 GitHub 에서 가져오기만 하므로
GitHub 쪽에 서버 열쇠를 두지 않는다. 이 파일 자신은 자동으로 바뀌지 않는다(손으로 설치).

    python3 deploy.py            새 코드가 있으면 배포
    python3 deploy.py --adopt    처음 한 번: 지금 운영 중인 코드가 레포와 같은지 보고 기준으로 삼는다
    python3 deploy.py --rehearse 지금 코드로 되돌리기 연습: 일부러 깨뜨리고 되돌아오는지 본다
끝날 때 0 = 할 일 없음 또는 배포됨, 1 = 배포 안 함 또는 되돌림.
"""
import difflib
import fcntl
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SLUG = "chapse57/podcast-pipeline"
REMOTE = os.environ.get("DEPLOY_REMOTE", f"https://github.com/{SLUG}.git")
API = os.environ.get("DEPLOY_API", "https://api.github.com")
CHECK_NAME = "tests"                      # .github/workflows/tests.yml 의 job 이름

LIVE = Path.home() / "podcast" / "py"     # 운영 폴더
BASE = Path.home() / "podcast" / "deploy"
REPO = BASE / "repo"                      # 가져오기 전용 사본
PREV = BASE / "prev"                      # 바꾸기 전 코드
STATE = BASE / "state.json"
SMOKE = Path(__file__).resolve().parent / "smoke.py"
PYTHON = os.environ.get("DEPLOY_PYTHON", str(LIVE / "venv" / "bin" / "python"))
SERVICES = ["podcast-daily.service", "podcast-episodes.service", "podcast-dashboard.service"]
QUIET = [("08:20", "09:15"), ("20:20", "20:50")]   # 수집, 대시보드, 에피소드, 백업이 도는 시간 (KST)
KEEP = 5


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True).stdout


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    tmp.replace(STATE)


def webhook():
    for line in (LIVE / ".env").read_text().splitlines():
        if line.strip().startswith("DISCORD_WEBHOOK="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def notify(text):
    now = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%m-%d %H:%M")
    message = f"[podcast-deploy] {text} ({socket.gethostname()}, {now} KST)"
    print(message)
    try:
        url = webhook()
        if not url:
            return print("알림 주소 없음")
        request = urllib.request.Request(
            url, data=json.dumps({"content": message[:1900]}).encode(), method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "podcast-deploy/1.0"})
        urllib.request.urlopen(request, timeout=15).close()
    except OSError as error:              # 알림을 못 보내도 되돌리기는 끝까지 한다
        print(f"알림 보내기 실패 ({error})")


def ci_result(sha):
    """GitHub 자동 시험 결과: success / failure / None(아직 안 끝남)."""
    request = urllib.request.Request(
        f"{API}/repos/{SLUG}/commits/{sha}/check-runs",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "podcast-deploy/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        runs = [r for r in json.load(response)["check_runs"] if r["name"] == CHECK_NAME]
    if not runs or any(r["status"] != "completed" for r in runs):
        return None
    return "success" if all(r["conclusion"] == "success" for r in runs) else "failure"


def busy():
    now = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%H:%M")
    if any(start <= now < end for start, end in QUIET):
        return f"수집 시간대 ({now})"
    for unit in SERVICES:
        out = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        if out in ("active", "activating"):
            return f"{unit} 실행 중"
    return None


def tree(sha):
    """그 커밋의 python/ 폴더: {파일 이름: 내용}"""
    names = git("ls-tree", "--name-only", sha, "python/").split()
    return {Path(n).name: subprocess.run(["git", "-C", str(REPO), "show", f"{sha}:{n}"],
                                         check=True, capture_output=True).stdout for n in names}


def differs(files):
    """운영 폴더의 내용이 files 와 다른 파일 이름."""
    return sorted(n for n, body in files.items()
                  if not (LIVE / n).exists() or (LIVE / n).read_bytes() != body)


def smoke(code):
    done = subprocess.run([PYTHON, str(SMOKE), "--code", str(code)], capture_output=True, text=True, timeout=300)
    print(done.stdout, end="")
    if done.returncode == 0:
        return None
    return (done.stderr.strip() or done.stdout.strip() or f"종료 {done.returncode}").splitlines()[-1]


def put(files):
    for name, body in files.items():
        target = LIVE / name
        tmp = LIVE / f".{name}.new"
        tmp.write_bytes(body)
        os.chmod(tmp, target.stat().st_mode & 0o777 if target.exists() else (0o755 if name.endswith(".sh") else 0o644))
        os.replace(tmp, target)           # 반쯤 쓴 파일이 실행되는 일이 없게 한 번에 바꾼다


def swap(files, label, sabotage=False):
    """files 로 바꾸고 확인한다. 실패하면 되돌린다. 문제가 있으면 그 이유를 돌려준다."""
    backup = PREV / f"{datetime.now(ZoneInfo('Asia/Seoul')):%Y%m%dT%H%M%S}-{label}"
    backup.mkdir(parents=True)
    old, added = {}, []
    for name in files:
        if (LIVE / name).exists():
            shutil.copy2(LIVE / name, backup / name)
            old[name] = (LIVE / name).read_bytes()
        else:
            added.append(name)
    try:
        put(files)
        if sabotage:
            put({"load_raw.py": files["load_raw.py"] + b"\nraise RuntimeError('rehearsal')\n"})
            print("연습: load_raw.py 를 일부러 깨뜨림")
        reason = smoke(LIVE)
    except Exception as error:
        reason = f"{type(error).__name__}: {error}"
    if reason is None:
        for folder in sorted(PREV.iterdir())[:-KEEP]:
            shutil.rmtree(folder)
        return None
    print(f"문제: {reason}\n되돌리는 중")
    put(old)
    for name in added:
        (LIVE / name).unlink(missing_ok=True)
    again = smoke(LIVE)
    return reason + (" → 이전 코드로 되돌렸고 정상" if again is None else f" → 되돌렸지만 확인 실패: {again}. 직접 봐야 함")


def deploy():
    state = load_state()
    if "deployed" not in state:
        print("기준이 없다. 먼저 --adopt")
        return 1
    git("fetch", "-q", "origin", "main")
    sha = git("rev-parse", "origin/main").strip()
    if sha in (state["deployed"], state.get("rejected")):
        print(f"새 코드 없음 ({sha[:7]})")
        return 0
    title = git("log", "-1", "--format=%s", sha).strip()

    result = ci_result(sha)
    if result is None:
        print(f"자동 시험이 아직 안 끝남 ({sha[:7]}). 다음에 다시 본다")
        return 0

    def reject(why):
        state["rejected"] = sha
        save_state(state)
        notify(f"배포 안 함 {sha[:7]} \"{title}\": {why}")
        return 1

    if result != "success":
        return reject("자동 시험 실패. 서버 코드는 그대로")

    new, base = tree(sha), tree(state["deployed"])
    edited = differs(base)
    if edited:                            # 서버에서 손으로 고친 것을 말없이 덮어쓰지 않는다
        return reject(f"서버에서 직접 고친 파일이 있음: {', '.join(edited)}")
    changed = {n: b for n, b in new.items() if base.get(n) != b}
    by_hand = [f for f in git("diff", "--name-only", state["deployed"], sha).split()
               if f.startswith(("sql/", "systemd/", "deploy/")) or f == "compose.yaml"]
    by_hand += [f"python/{n} (지워짐)" for n in base if n not in new]
    note = f" / 손으로 반영할 것: {', '.join(by_hand)}" if by_hand else ""

    if changed:
        why = busy()
        if why:
            print(f"기다림: {why}")
            return 0
        git("checkout", "-q", "--force", "--detach", sha)
        print(f"== 바꾸기 전 확인 ({sha[:7]}) ==")
        reason = smoke(REPO / "python")
        if reason:
            return reject(f"바꾸기 전 확인 실패: {reason}. 서버 코드는 그대로")
        print("== 바꾸고 다시 확인 ==")
        reason = swap(changed, sha[:7])
        if reason:
            return reject(f"바꾼 뒤 확인 실패: {reason}")

    state["deployed"] = sha
    state.pop("rejected", None)
    save_state(state)
    if changed or by_hand:
        notify(f"배포 {sha[:7]} \"{title}\": {', '.join(sorted(changed)) or '바뀐 코드 없음'}{note}")
    else:
        print(f"서버 코드와 상관없는 변경 ({sha[:7]})")
    return 0


def adopt():
    BASE.mkdir(parents=True, exist_ok=True)
    if not REPO.exists():
        subprocess.run(["git", "clone", "-q", REMOTE, str(REPO)], check=True)
    git("fetch", "-q", "origin", "main")
    sha = git("rev-parse", "origin/main").strip()
    different = differs(tree(sha))
    if different:
        print(f"운영 폴더가 레포({sha[:7]})와 다르다: {', '.join(different)}\n기준으로 삼지 않았다. 먼저 맞춰야 한다")
        for name in different:
            here = (LIVE / name).read_text().splitlines() if (LIVE / name).exists() else ["(파일 없음)"]
            lines = difflib.unified_diff(tree(sha)[name].decode().splitlines(), here, f"레포/{name}", f"서버/{name}", "", "", 0, "")
            print("\n".join(list(lines)[:15]))
        return 1
    reason = smoke(LIVE)
    if reason:
        print(f"지금 코드가 확인을 통과하지 못함: {reason}")
        return 1
    save_state({"deployed": sha})
    print(f"기준 {sha[:7]} 저장")
    return 0


def rehearse():
    state = load_state()
    files = tree(state["deployed"])
    if differs(files):
        print("운영 폴더가 기준과 달라 연습하지 않는다")
        return 1
    why = busy()
    if why:
        print(f"지금은 연습하지 않는다: {why}")
        return 1
    reason = swap({"load_raw.py": files["load_raw.py"]}, "rehearsal", sabotage=True)
    left = differs(files)
    good = reason is not None and reason.endswith("되돌렸고 정상") and not left
    notify(f"되돌리기 연습 {'성공' if good else '실패'}: {reason}")
    return 0 if good else 1


def main():
    BASE.mkdir(parents=True, exist_ok=True)
    with open(BASE / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("다른 배포가 도는 중")
            return 0
        return {"--adopt": adopt, "--rehearse": rehearse}.get((sys.argv[1:] or [""])[0], deploy)()


if __name__ == "__main__":
    sys.exit(main())
