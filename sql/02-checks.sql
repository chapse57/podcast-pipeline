-- 02-checks.sql
-- Make 수집기가 "걸렀다"는 게 진짜인지 서버에서 다시 검사한다.
-- 읽기만 한다. 표를 바꾸거나 지우는 문장은 없다. 몇 번을 돌려도 된다.
--
-- 예상값은 2026-12-08 08:10 실행까지(14일치) 시트 기준. 12/08 12:00 KST에 Claude가 브라우저로 직접 센 값.
-- 12/07 08:10 실행 뒤 시트를 손으로 정리했다: 중복 38행 삭제, RSS 없는 채널 1행을 Failures로 옮김.
-- 정리 전 결과(12/07: 데이터 정상 48/52 = 92.3%)는 운영 기록에 따로 있다. 이 파일 결과와 섞지 않는다.
-- 시각은 시트에 UTC로 적혀 있어서 날짜를 셀 때는 한국 시간으로 바꿔서 센다.

\pset footer off

\echo
\echo '== 1. 행 수 ==  예상: sheet1 48 / runs 56 / failures 1'
SELECT 'sheet1' AS tab, count(*) AS rows FROM raw_sheet1
UNION ALL SELECT 'runs', count(*) FROM raw_runs
UNION ALL SELECT 'failures', count(*) FROM raw_failures;

\echo
\echo '== 2. 며칠 돌았나 ==  예상: 11-25 ~ 12-08, 14일'
SELECT min(day) AS first_day, max(day) AS last_day, count(*) AS days
FROM (
  SELECT DISTINCT (ranat::timestamptz AT TIME ZONE 'Asia/Seoul')::date AS day
  FROM raw_runs
) d;

\echo
\echo '== 3. 하루 4번이 아닌 날 (빠진 날 포함) ==  예상: 0행'
WITH d AS (
  SELECT (ranat::timestamptz AT TIME ZONE 'Asia/Seoul')::date AS day, count(*) AS runs
  FROM raw_runs
  GROUP BY 1
), cal AS (
  SELECT generate_series(min(day), max(day), interval '1 day')::date AS day FROM d
)
SELECT cal.day, coalesce(d.runs, 0) AS runs
FROM cal LEFT JOIN d USING (day)
WHERE coalesce(d.runs, 0) <> 4
ORDER BY 1;

\echo
\echo '== 4. status가 ok가 아닌 실행 ==  예상: 0행'
SELECT ranat::timestamptz AT TIME ZONE 'Asia/Seoul' AS ran_kst, term, found, inserted, status
FROM raw_runs
WHERE status IS DISTINCT FROM 'ok'
ORDER BY 1;

\echo
\echo '== 5. 적재 숫자 맞추기: Runs의 inserted 합 = Sheet1 행 수? (12/07 손 정리 전·후로 나눠 셈) =='
\echo '   1 정리 전: 정리로 뺀 행만큼 차이  예상: 86 / 47 / 39 (중복 38 + Failures로 옮김 1)'
\echo '   2 정리 후: 차이 0이어야 정상      예상: 1 / 1 / 0'
\echo '   경계 12/08 00:00 KST. 정리는 12/07 08:10 실행 뒤, 12/08 08:10 실행 전에 했다. 그 사이 실행이 없어 경계를 그 안 어디에 둬도 같다'
WITH cut AS (
  SELECT timestamptz '2026-12-08 00:00:00+09' AS at
), ins AS (
  SELECT CASE WHEN ranat::timestamptz < (SELECT at FROM cut) THEN '1 정리 전' ELSE '2 정리 후' END AS period,
         sum(NULLIF(inserted, '')::int) AS runs_inserted_sum
  FROM raw_runs
  GROUP BY 1
), saved AS (
  SELECT CASE WHEN savedat::timestamptz < (SELECT at FROM cut) THEN '1 정리 전' ELSE '2 정리 후' END AS period,
         count(*) AS sheet1_rows
  FROM raw_sheet1
  GROUP BY 1
)
SELECT period,
       coalesce(i.runs_inserted_sum, 0)                               AS runs_inserted_sum,
       coalesce(s.sheet1_rows, 0)                                     AS sheet1_rows,
       coalesce(i.runs_inserted_sum, 0) - coalesce(s.sheet1_rows, 0)  AS diff
FROM ins i FULL JOIN saved s USING (period)
ORDER BY period;

\echo
\echo '== 6. 중복 (trackId 기준) ==  예상: 48행 / 고유 48 / 중복 0 (12/07에 손으로 지움)'
SELECT count(*)                           AS rows,
       count(DISTINCT trackid)            AS unique_shows,
       count(*) - count(DISTINCT trackid) AS duplicate_rows
FROM raw_sheet1;

\echo
\echo '== 6-1. 중복이 어느 날짜끼리 겹쳤나 ==  예상: 0행'
SELECT saved_kst, count(*) AS shows
FROM (
  SELECT trackid,
         string_agg(to_char(savedat::timestamptz AT TIME ZONE 'Asia/Seoul', 'MM-DD'), ', ' ORDER BY savedat) AS saved_kst
  FROM raw_sheet1
  GROUP BY trackid
  HAVING count(*) > 1
) x
GROUP BY saved_kst
ORDER BY saved_kst;

\echo
\echo '== 7. 이상 신호: 이미 저장된 검색어인데 결과가 전부 새로 들어간 실행 =='
\echo '   (중복 방지가 꺼졌을 때 나오는 모양. 11/26 장애를 이 규칙이 잡는지 보는 것)  예상: 11-26 08:10, 4행'
\echo '   정리 때 지운 건 채널마다 두 번째(11/26) 행이라 앞선 11/25 행이 남아 있다. 그래서 정리 뒤에도 그대로 잡혀야 한다'
WITH r AS (
  SELECT ranat::timestamptz        AS ran,
         term,
         NULLIF(found, '')::int    AS found,
         NULLIF(inserted, '')::int AS inserted,
         status
  FROM raw_runs
)
SELECT ran AT TIME ZONE 'Asia/Seoul' AS ran_kst, term, found, inserted
FROM r
WHERE status = 'ok'
  AND found > 0
  AND inserted = found
  AND EXISTS (
    SELECT 1 FROM raw_sheet1 s
    WHERE s.searchterm = r.term
      AND s.savedat::timestamptz < r.ran - interval '1 hour'
  )
ORDER BY ran, term;

\echo
\echo '== 8. RSS 주소가 빈 채널 ==  예상: 0행 (StartUp Podcast는 12/07에 Failures로 옮김)'
SELECT trackid, min(title) AS title, count(*) AS rows
FROM raw_sheet1
WHERE coalesce(trim(rssurl), '') = ''
GROUP BY trackid
ORDER BY trackid;

\echo
\echo '== 9. RSS 주소가 http(암호화 안 됨)인 채널 ==  예상: 1개 채널 (Science of Running), 1행 (중복 행만 지우고 채널은 표시만 해 둠)'
SELECT trackid, min(title) AS title, min(rssurl) AS rssurl, count(*) AS rows
FROM raw_sheet1
WHERE rssurl ILIKE 'http://%'
GROUP BY trackid
ORDER BY trackid;

\echo
\echo '== 10. Failures 이유별 ==  예상: no_rss 1 (12/07에 손으로 옮긴 StartUp Podcast. no_rss 분기가 실제로 넣은 행은 아직 0)'
SELECT errortype, count(*) AS rows
FROM raw_failures
GROUP BY errortype
ORDER BY 2 DESC;

\echo
\echo '== 10-1. Failures로 보낸 채널이 Sheet1에 다시 들어왔나 (Index에 Failures!F:F를 넣은 효과) ==  예상: 0행'
SELECT f.trackid, f.errortype, s.title,
       s.savedat::timestamptz AT TIME ZONE 'Asia/Seoul' AS saved_kst
FROM raw_failures f
JOIN raw_sheet1 s ON trim(s.trackid) = trim(f.trackid)
WHERE coalesce(trim(f.trackid), '') <> ''
ORDER BY f.trackid, saved_kst;

\echo
\echo '== 11. 요약 ==  예상: 실행 56 / status ok 56 (100.0%) / 데이터 정상 52 (92.9%)'
\echo '   12/07(실행 52회) 기준은 48/52 = 92.3%. 분모만 늘어 비율이 바뀐 것이고 새로 깨진 실행은 없어야 한다'
\echo '   데이터 정상 = 전체 실행 - 7번 규칙에 걸린 실행. 7번이 못 잡는 문제는 여기 안 잡힌다'
WITH r AS (
  SELECT ranat::timestamptz        AS ran,
         term,
         NULLIF(found, '')::int    AS found,
         NULLIF(inserted, '')::int AS inserted,
         status
  FROM raw_runs
), flagged AS (
  SELECT 1
  FROM r
  WHERE status = 'ok'
    AND found > 0
    AND inserted = found
    AND EXISTS (
      SELECT 1 FROM raw_sheet1 s
      WHERE s.searchterm = r.term
        AND s.savedat::timestamptz < r.ran - interval '1 hour'
    )
)
SELECT count(*) AS runs,
       count(*) FILTER (WHERE status = 'ok') AS status_ok,
       round(100.0 * count(*) FILTER (WHERE status = 'ok') / count(*), 1) AS status_ok_pct,
       count(*) - (SELECT count(*) FROM flagged) AS data_ok,
       round(100.0 * (count(*) - (SELECT count(*) FROM flagged)) / count(*), 1) AS data_ok_pct
FROM r;
