-- collect.sql
-- 검색어 하나의 아이튠즈 응답(JSON 파일)을 읽어 shows / failures / runs / show_snapshots 에 넣는다.
-- podcast-daily 가 검색어마다 한 번씩 부른다. 변수: term(검색어), file(컨테이너 안 JSON 경로)
-- 한 묶음(트랜잭션)이다. 중간에 하나라도 걸리면 그 검색어는 아무것도 안 들어간다.
--   이미 있는 채널            -> 건너뜀 (trackid 고유 키)
--   RSS 주소가 없는 채널       -> shows 대신 failures 에 no_rss 로 한 번만 남김
--   제목이 비었거나 숫자가 이상 -> 제약에 걸려 이 검색어 전체가 실패 -> 스크립트가 알림
\set ON_ERROR_STOP on
BEGIN;

CREATE TEMP TABLE fetched ON COMMIT DROP AS
SELECT x, ord::integer AS pos
FROM jsonb_array_elements(pg_read_file(:'file')::jsonb -> 'results') WITH ORDINALITY AS t(x, ord);

WITH ins AS (
  INSERT INTO shows (trackid, title, host, genre, episodes, rssurl, appleurl, searchterm, savedat)
  SELECT coalesce(x->>'trackId', x->>'collectionId')::bigint,
         coalesce(x->>'trackName', x->>'collectionName'),
         x->>'artistName',
         x->>'primaryGenreName',
         (x->>'trackCount')::integer,
         trim(x->>'feedUrl'),
         coalesce(x->>'trackViewUrl', x->>'collectionViewUrl'),
         :'term',
         now()
  FROM fetched
  WHERE coalesce(trim(x->>'feedUrl'), '') <> ''
  ON CONFLICT (trackid) DO NOTHING
  RETURNING 1
), nf AS (
  INSERT INTO failures (failedat, searchterm, errortype, errormessage, requesturl, trackid)
  SELECT now(), :'term', 'no_rss',
         'feedUrl empty: ' || coalesce(f.x->>'trackName', f.x->>'collectionName', '?'),
         NULL,
         coalesce(f.x->>'trackId', f.x->>'collectionId')::bigint
  FROM fetched f
  WHERE coalesce(trim(f.x->>'feedUrl'), '') = ''
    AND NOT EXISTS (
      SELECT 1 FROM failures z
      WHERE z.errortype = 'no_rss'
        AND z.trackid = coalesce(f.x->>'trackId', f.x->>'collectionId')::bigint
    )
  RETURNING 1
)
INSERT INTO runs (ranat, term, found, inserted, status, source)
SELECT now(), :'term',
       (SELECT count(*) FROM fetched),
       (SELECT count(*) FROM ins),
       CASE WHEN (SELECT count(*) FROM fetched) = 0 THEN 'no_results' ELSE 'ok' END,
       'server'
FROM (SELECT count(*) FROM nf) AS force_nf;

-- 오늘 본 그대로를 스냅샷에 남긴다. 이미 있는 채널도, RSS 없는 채널도 전부.
-- 같은 날 다시 돌리면 그날 행을 새 값으로 바꾼다(하루에 한 행).
INSERT INTO show_snapshots (snap_date, term, trackid, pos, episodes, release_date, title, src, fetched_at)
SELECT DISTINCT ON (coalesce(x->>'trackId', x->>'collectionId')::bigint)
       (now() AT TIME ZONE 'Asia/Seoul')::date,
       :'term',
       coalesce(x->>'trackId', x->>'collectionId')::bigint,
       pos,
       (x->>'trackCount')::integer,
       (x->>'releaseDate')::timestamptz,
       coalesce(x->>'trackName', x->>'collectionName'),
       'server',
       now()
FROM fetched
ORDER BY coalesce(x->>'trackId', x->>'collectionId')::bigint, pos
ON CONFLICT (snap_date, term, trackid) DO UPDATE
SET pos = EXCLUDED.pos, episodes = EXCLUDED.episodes, release_date = EXCLUDED.release_date,
    title = EXCLUDED.title, src = EXCLUDED.src, fetched_at = EXCLUDED.fetched_at;

COMMIT;
