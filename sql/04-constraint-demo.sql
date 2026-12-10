-- 04-constraint-demo.sql
-- 정리 전 시트(12/07 CSV, 86행)를 정식 표와 같은 제약을 가진 표에 넣어 본다.
-- 시트에서는 그대로 들어갔던 나쁜 행을 DB가 실제로 거부하는지 보는 것.
-- 임시 표만 쓴다. 끝나면 전부 사라지고 shows·raw_ 표는 그대로다. 몇 번을 돌려도 된다.
-- 03-tables를 먼저 돌린 뒤에 돌린다. /import/sheet1-1207.csv 가 있어야 한다.
-- 1번과 2번의 ERROR는 일부러 내는 것이다. 그게 이 파일의 목적이다.

\pset footer off

CREATE TEMP TABLE old_raw (
  trackid text, title text, host text, genre text, episodes text,
  rssurl text, appleurl text, searchterm text, savedat text
);
COPY old_raw FROM '/import/sheet1-1207.csv' WITH (FORMAT csv, HEADER true);

CREATE TEMP TABLE shows_demo (LIKE shows INCLUDING ALL);

\echo
\echo '== 0. 정리 전 시트 ==  예상: 86행'
SELECT count(*) AS rows FROM old_raw;

\echo
\echo '== 1. 86행을 그대로 넣기 ==  예상: ERROR, not-null constraint "rssurl" (RSS 주소가 빈 StartUp Podcast에서 멈춤)'
INSERT INTO shows_demo
SELECT trim(trackid)::bigint, title, host, genre, NULLIF(trim(episodes), '')::integer,
       trim(rssurl), appleurl, searchterm, savedat::timestamptz
FROM old_raw ORDER BY savedat;

\echo
\echo '== 2. RSS 빈 행만 빼고 넣기 ==  예상: ERROR, duplicate key (11/26에 다시 들어온 첫 채널에서 멈춤)'
INSERT INTO shows_demo
SELECT trim(trackid)::bigint, title, host, genre, NULLIF(trim(episodes), '')::integer,
       trim(rssurl), appleurl, searchterm, savedat::timestamptz
FROM old_raw WHERE trim(coalesce(rssurl, '')) <> '' ORDER BY savedat;

\echo
\echo '== 1·2 뒤 표에 남은 행 ==  예상: 0 (하나라도 걸리면 그 INSERT 전체가 취소된다)'
SELECT count(*) AS rows FROM shows_demo;

\echo
\echo '== 3. 중복은 건너뛰라고 하고 넣기 (ON CONFLICT DO NOTHING) ==  예상: INSERT 0 47'
INSERT INTO shows_demo
SELECT trim(trackid)::bigint, title, host, genre, NULLIF(trim(episodes), '')::integer,
       trim(rssurl), appleurl, searchterm, savedat::timestamptz
FROM old_raw WHERE trim(coalesce(rssurl, '')) <> '' ORDER BY savedat
ON CONFLICT (trackid) DO NOTHING;

\echo
\echo '== 4. 86행이 어디로 갔나 ==  예상: 86 = 들어감 47 + 중복이라 거부 37 + RSS 없어 거부 2'
\echo '   시트 기준 "중복 38행"과 1 차이: 38 중 1행은 StartUp Podcast의 두 번째 행인데, 여기서는 RSS 없음으로 먼저 걸린다'
SELECT (SELECT count(*) FROM old_raw)                                               AS sheet_rows,
       (SELECT count(*) FROM shows_demo)                                            AS accepted,
       (SELECT count(*) FROM old_raw WHERE trim(coalesce(rssurl, '')) <> '')
         - (SELECT count(*) FROM shows_demo)                                        AS rejected_duplicate,
       (SELECT count(*) FROM old_raw WHERE trim(coalesce(rssurl, '')) = '')         AS rejected_no_rss;
