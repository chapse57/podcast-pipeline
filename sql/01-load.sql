-- 01-load.sql
-- 구글 시트에서 받은 CSV 세 개를 손대지 않고 그대로 넣는다 (원본 보관용 raw_ 표).
-- 모든 칸을 글자(text)로 받는다. 형식이 이상한 값이 있어도 넣는 단계에서 튕기지 않게 하려는 것.
-- 다시 돌리면 기존 raw_ 표를 지우고 새 CSV로 다시 넣는다. (내일 CSV를 다시 받아도 이 파일 그대로 쓰면 됨)
-- 첫 줄(헤더)은 이름을 보지 않고 건너뛴다. 그래서 Failures 헤더의 공백은 여기서는 문제가 안 된다.
-- 12/08 수정: 12/07에 Failures에 F열 trackId가 생겼다. raw_failures에 trackid 열을 더했다.
--   안 고치면 COPY가 'extra data after last expected column'으로 멈춘다.

DROP TABLE IF EXISTS raw_sheet1, raw_runs, raw_failures;

CREATE TABLE raw_sheet1 (
  trackid    text,
  title      text,
  host       text,
  genre      text,
  episodes   text,
  rssurl     text,
  appleurl   text,
  searchterm text,
  savedat    text
);

CREATE TABLE raw_runs (
  ranat    text,
  term     text,
  found    text,
  inserted text,
  status   text
);

CREATE TABLE raw_failures (
  failedat     text,
  searchterm   text,
  errortype    text,
  errormessage text,
  requesturl   text,
  trackid      text
);

COPY raw_sheet1   FROM '/import/sheet1.csv'   WITH (FORMAT csv, HEADER true);
COPY raw_runs     FROM '/import/runs.csv'     WITH (FORMAT csv, HEADER true);
COPY raw_failures FROM '/import/failures.csv' WITH (FORMAT csv, HEADER true);

\echo '== 넣은 행 수 =='
SELECT 'sheet1' AS tab, count(*) AS rows FROM raw_sheet1
UNION ALL SELECT 'runs', count(*) FROM raw_runs
UNION ALL SELECT 'failures', count(*) FROM raw_failures;
