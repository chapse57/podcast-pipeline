-- 03-tables.sql
-- raw_ 표(글자 그대로, 아무 제한 없음) 옆에 정식 표를 만든다.
-- 정식 표는 DB가 직접 막는다: 같은 채널 두 번, RSS 없는 채널, 숫자·시각이 아닌 값.
-- 02-checks는 "들어온 뒤에 찾는" 검사이고, 이 표의 제약은 "들어올 때 막는" 장치다.
-- 01-load를 먼저 돌린 뒤에 돌린다. 다시 돌리면 정식 표를 지우고 raw_ 표에서 새로 채운다.
-- raw_ 표는 건드리지 않는다.
-- 12/08 추가: 서버가 직접 모으기 시작한 뒤에는 이 파일을 다시 돌리면 안 된다(서버가 모은 행이 지워진다).
--   그래서 서버 실행 기록이 하나라도 있으면 맨 앞에서 멈춘다.

\set ON_ERROR_STOP on

DO $$
DECLARE n bigint := 0;
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'runs' AND column_name = 'source') THEN
    EXECUTE 'SELECT count(*) FROM runs WHERE source = ''server''' INTO n;
  END IF;
  IF n > 0 THEN
    RAISE EXCEPTION '서버가 직접 모은 실행 기록이 % 건 있다. 03을 다시 돌리면 지워진다. 멈춤', n;
  END IF;
END $$;

DROP TABLE IF EXISTS shows, runs, failures;

CREATE TABLE shows (
  trackid    bigint      PRIMARY KEY,                             -- 같은 채널은 한 번만
  title      text        NOT NULL CHECK (trim(title) <> ''),
  host       text,
  genre      text,
  episodes   integer     CHECK (episodes >= 0),
  rssurl     text        NOT NULL CHECK (rssurl ~* '^https?://'),  -- RSS 없는 채널은 못 들어온다
  appleurl   text,
  searchterm text        NOT NULL,
  savedat    timestamptz NOT NULL
);

CREATE TABLE runs (
  ranat    timestamptz NOT NULL,
  term     text        NOT NULL,
  found    integer     NOT NULL CHECK (found >= 0),
  inserted integer     NOT NULL CHECK (inserted >= 0 AND inserted <= found),  -- 찾은 것보다 많이 넣을 수 없다
  status   text        NOT NULL,
  source   text        NOT NULL DEFAULT 'make',   -- make: 시트에서 옮긴 기록 / server: 서버가 직접 모은 기록
  PRIMARY KEY (ranat, term)
);

CREATE TABLE failures (
  failedat     timestamptz NOT NULL,
  searchterm   text,
  errortype    text        NOT NULL,
  errormessage text,
  requesturl   text,
  trackid      bigint
);

INSERT INTO shows
SELECT trim(trackid)::bigint, title, host, genre, NULLIF(trim(episodes), '')::integer,
       trim(rssurl), appleurl, searchterm, savedat::timestamptz
FROM raw_sheet1;

INSERT INTO runs (ranat, term, found, inserted, status)
SELECT ranat::timestamptz, term, found::integer, inserted::integer, status
FROM raw_runs;

INSERT INTO failures
SELECT failedat::timestamptz, searchterm, errortype, errormessage, requesturl,
       NULLIF(trim(trackid), '')::bigint
FROM raw_failures;

\echo
\echo '== 정식 표에 들어간 행 수 ==  예상: shows 48 / runs 56 / failures 1 (raw_ 표와 같아야 한다)'
SELECT 'shows' AS tab, count(*) AS rows FROM shows
UNION ALL SELECT 'runs', count(*) FROM runs
UNION ALL SELECT 'failures', count(*) FROM failures;
