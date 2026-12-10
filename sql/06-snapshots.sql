-- 06-snapshots.sql
-- 한 번만 돌린다. 다시 돌려도 아무 일 없다.
-- 문제: shows 는 채널을 처음 본 날의 값에서 멈춘다(이미 있는 채널은 건너뛰므로).
--       12/08 에 원본과 비교하니 39개 중 26개의 에피소드 수가 달랐다.
-- 해결: shows 는 "처음 본 날의 기록"으로 그대로 두고,
--       매일 검색 결과를 그대로 쌓는 표 show_snapshots 를 따로 둔다(정기 스냅샷).
--       하루 · 검색어 · 채널마다 한 행. 같은 날 여러 번 돌리면 그날 행은 마지막 실행 값으로 바뀐다.
\set ON_ERROR_STOP on

CREATE TABLE IF NOT EXISTS show_snapshots (
  snap_date    date        NOT NULL,              -- 한국 날짜
  term         text        NOT NULL,              -- 검색어
  trackid      bigint      NOT NULL,
  pos          integer     CHECK (pos >= 1),      -- 검색 결과에서 몇 번째였나 (옛 기록은 모름 = NULL)
  episodes     integer     CHECK (episodes >= 0),
  release_date timestamptz,                       -- 가장 최근 에피소드가 나온 때 (옛 기록은 모름 = NULL)
  title        text,
  src          text        NOT NULL,              -- server: 서버가 그날 본 값 / first-seen: shows 의 처음 값에서 옮김
  fetched_at   timestamptz NOT NULL,
  PRIMARY KEY (snap_date, term, trackid)
);

COMMENT ON COLUMN shows.episodes IS '채널을 처음 저장한 날의 에피소드 수. 그 뒤로 갱신하지 않는다. 지금 값은 show_snapshots / show_current 를 본다';

-- 출발점: shows 에 남아 있는 "처음 본 날의 값"을 그 날짜의 스냅샷으로 옮긴다.
INSERT INTO show_snapshots (snap_date, term, trackid, pos, episodes, release_date, title, src, fetched_at)
SELECT (savedat AT TIME ZONE 'Asia/Seoul')::date, searchterm, trackid, NULL, episodes, NULL, title, 'first-seen', savedat
FROM shows
ON CONFLICT (snap_date, term, trackid) DO NOTHING;

-- 채널마다 "처음 값"과 "서버가 마지막으로 본 값"을 나란히 보는 창
CREATE OR REPLACE VIEW show_current AS
SELECT s.trackid, s.title, s.searchterm,
       s.episodes                               AS episodes_first,
       (s.savedat AT TIME ZONE 'Asia/Seoul')::date AS first_saved,
       l.episodes                               AS episodes_now,
       l.snap_date                              AS last_seen,
       l.release_date                           AS last_release
FROM shows s
LEFT JOIN LATERAL (
  SELECT n.episodes, n.snap_date, n.release_date
  FROM show_snapshots n
  WHERE n.trackid = s.trackid AND n.src = 'server'
  ORDER BY n.snap_date DESC, n.fetched_at DESC
  LIMIT 1
) l ON true;

\echo '== 스냅샷 출처별 행 수 ==  예상: first-seen 48 (서버 행은 다음 실행부터 쌓인다)'
SELECT src, count(*) AS rows, min(snap_date) AS first_day, max(snap_date) AS last_day
FROM show_snapshots GROUP BY src ORDER BY src;
