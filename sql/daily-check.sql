-- daily-check.sql
-- 방금 끝난 실행을 검사한다. 문제 하나에 한 줄을 낸다. 아무 줄도 안 나오면 합격.
-- 읽기만 한다. 변수: since(이번 실행이 시작된 시각), n_terms(검색어 수), max_new_failures(한 번에 failures 로 가도 되는 최대 수)
WITH this_run AS (
  SELECT * FROM runs WHERE source = 'server' AND ranat >= :'since'::timestamptz
), new_shows AS (
  SELECT count(*) AS n FROM shows WHERE savedat >= :'since'::timestamptz
)
-- 빠짐: 검색어 수만큼 기록이 남았나
SELECT '빠짐: 이번 실행 기록 ' || count(*) || '건 (' || :'n_terms' || '건이어야 함)'
FROM this_run HAVING count(*) <> :'n_terms'::int
UNION ALL
-- 빠짐: 어제 서버 실행이 하나도 없었나 (서버가 모으기 시작한 다음 날부터 봄)
SELECT '빠짐: 어제(' || to_char((now() AT TIME ZONE 'Asia/Seoul')::date - 1, 'MM-DD') || ') 서버 실행 0건'
WHERE EXISTS (SELECT 1 FROM runs WHERE source = 'server'
              AND (ranat AT TIME ZONE 'Asia/Seoul')::date < (now() AT TIME ZONE 'Asia/Seoul')::date - 1)
  AND NOT EXISTS (SELECT 1 FROM runs WHERE source = 'server'
              AND (ranat AT TIME ZONE 'Asia/Seoul')::date = (now() AT TIME ZONE 'Asia/Seoul')::date - 1)
UNION ALL
-- 실패: ok 가 아닌 실행
SELECT '실패: ' || term || ' status=' || status FROM this_run WHERE status <> 'ok'
UNION ALL
-- 숫자 불일치: 넣었다고 적은 수 = 실제로 들어간 행 수
SELECT '숫자 불일치: 기록상 inserted 합 ' || coalesce(sum(inserted), 0) || ' / 실제 새 행 ' || (SELECT n FROM new_shows)
FROM this_run HAVING coalesce(sum(inserted), 0) <> (SELECT n FROM new_shows)
UNION ALL
-- 이상 신호(02의 7번): 이미 모아 둔 검색어인데 찾은 결과가 전부 새로 들어감
SELECT '이상 신호: ' || t.term || ' 찾은 ' || t.found || '개가 전부 새로 들어감'
FROM this_run t
WHERE t.found > 0 AND t.inserted = t.found
  AND EXISTS (SELECT 1 FROM shows s WHERE s.searchterm = t.term AND s.savedat < t.ranat - interval '1 hour')
UNION ALL
-- 스냅샷 누락: 이번에 찾은 채널이 전부 스냅샷에 남았나
SELECT '스냅샷 누락: 찾은 ' || coalesce(sum(found), 0) || '개 / 스냅샷에 남은 '
       || (SELECT count(*) FROM show_snapshots WHERE fetched_at >= :'since'::timestamptz) || '행'
FROM this_run
HAVING coalesce(sum(found), 0) <> (SELECT count(*) FROM show_snapshots WHERE fetched_at >= :'since'::timestamptz)
UNION ALL
-- failures 급증: RSS 칸을 못 읽으면 본 채널이 거의 전부 failures 로 간다. 평소는 0~1개
SELECT 'failures 급증: 이번 실행에서 ' || count(*) || '개가 failures 로 감 (기준 ' || :'max_new_failures' || '개 이상)'
FROM failures WHERE failedat >= :'since'::timestamptz
HAVING count(*) >= :'max_new_failures'::int;
