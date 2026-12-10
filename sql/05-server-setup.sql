-- 05-server-setup.sql
-- 서버가 직접 모으기 전에 한 번만 돌린다. 다시 돌려도 아무 일 없다.
-- runs 표에 "누가 남긴 기록인가" 열을 더한다. 지금까지의 56행은 make, 앞으로 서버가 남기는 행은 server.
\set ON_ERROR_STOP on
ALTER TABLE runs ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'make';
\echo '== runs 기록 출처 ==  예상: make 56'
SELECT source, count(*) AS rows FROM runs GROUP BY source ORDER BY source;
