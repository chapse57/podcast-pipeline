#!/usr/bin/env bash
# parallel_run.sh: 같은 원본을 두 가지 방법으로 넣고 결과를 비교한다.
#   기준   : 지금 쓰는 collect.sql 그대로 -> pyref 스키마
#   Python : load_raw.py                  -> py 스키마
# 진짜 표(public)는 건드리지 않는다.
#   사용: bash ~/podcast/py/parallel_run.sh [--seed] [원본 폴더 이름]
#     --seed 를 붙이면 빈 표가 아니라 진짜 표의 지금 내용에서 출발한다
#     원본 폴더를 안 적으면 가장 최근 것
set -uo pipefail
DIR=/home/jinnu/podcast
PY="$DIR/py/venv/bin/python"
TERMS=("running" "politics" "true crime" "startup")
PSQL=(sudo docker compose -f "$DIR/compose.yaml" exec -T db
      psql -U podcast -d podcast -X -q -At -v ON_ERROR_STOP=1)

seed=()
if [[ "${1:-}" == "--seed" ]]; then
  seed=(--seed)
  shift
fi
run_id=${1:-$(ls "$DIR/import/raw" | sort | tail -n 1)}
raw="$DIR/import/raw/$run_id"
[[ -d "$raw" ]] || { echo "원본 폴더 없음: $raw"; exit 1; }
echo "== 원본: $run_id ${seed[*]:+(진짜 표 내용에서 출발)} =="

echo "SET client_min_messages = warning; CREATE SCHEMA IF NOT EXISTS pyref AUTHORIZATION podcast_py;" |
  "${PSQL[@]}" || { echo "pyref 스키마 준비 실패"; exit 1; }
"$PY" "$DIR/py/parallel_check.py" prepare "${seed[@]}" || exit 1

echo "-- 기준: collect.sql -> pyref"
for term in "${TERMS[@]}"; do
  slug=${term// /-}
  # search_path 를 pyref 로 바꿔서 collect.sql 이 진짜 표가 아니라 pyref 의 표에 쓰게 한다.
  # 안 바뀌었으면 collect.sql 을 시작하기 전에 멈춘다.
  { cat <<'GUARD'
SET search_path TO pyref;
DO $$ BEGIN
  IF current_schema() IS DISTINCT FROM 'pyref' THEN
    RAISE EXCEPTION 'search_path 가 pyref 가 아니다. 멈춘다';
  END IF;
END $$;
GUARD
    cat "$DIR/import/collect.sql"; } |
    "${PSQL[@]}" -v term="$term" -v file="/import/raw/$run_id/$slug.json" ||
    echo "  기준 넣기 실패: $term"
done

echo "-- Python: load_raw.py -> py"
"$PY" "$DIR/py/load_raw.py" "$raw"

echo "-- 비교"
"$PY" "$DIR/py/parallel_check.py" compare
