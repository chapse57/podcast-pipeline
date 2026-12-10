import json
from pathlib import Path

BASH_RAW = Path.home() / "podcast" / "import" / "raw"
PY_RAW = Path.home() / "podcast" / "py" / "raw"

bash_dir = sorted(BASH_RAW.iterdir())[-1]
py_dir = sorted(PY_RAW.iterdir())[-1]
print("bash  :", bash_dir.name)
print("python:", py_dir.name)

different = 0
for bash_file in sorted(bash_dir.glob("*.json")):
    py_file = py_dir / bash_file.name
    if not py_file.exists():
        print(f"  {bash_file.stem}: python 쪽에 파일 없음")
        different += 1
        continue

    bash_shows = json.loads(bash_file.read_bytes())["results"]
    py_shows = json.loads(py_file.read_bytes())["results"]
    bash_rows = [(show["trackId"], show.get("trackCount")) for show in bash_shows]
    py_rows = [(show["trackId"], show.get("trackCount")) for show in py_shows]

    if bash_rows == py_rows:
        print(f"  {bash_file.stem}: 같음 ({len(bash_rows)}개 채널, 순서와 에피소드 수까지)")
    else:
        different += 1
        print(f"  {bash_file.stem}: 다름")
        for position, (b, p) in enumerate(zip(bash_rows, py_rows), start=1):
            if b != p:
                print(f"    {position}번째: bash {b} / python {p}")
        if len(bash_rows) != len(py_rows):
            print(f"    채널 수: bash {len(bash_rows)} / python {len(py_rows)}")

print("== 전부 같음 ==" if different == 0 else f"== 다른 검색어 {different}개 ==")
