-- Python 전용 계정(podcast_py)과 연습용 자리(py 스키마). 몇 번을 돌려도 같은 결과.
-- 비밀번호는 이 파일에 없다. 실행할 때 pw 변수로 받는다.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'podcast_py') THEN
    CREATE ROLE podcast_py LOGIN;
  END IF;
END
$$;
ALTER ROLE podcast_py LOGIN PASSWORD :'pw';
CREATE SCHEMA IF NOT EXISTS py AUTHORIZATION podcast_py;
GRANT USAGE ON SCHEMA public TO podcast_py;
GRANT SELECT ON shows, show_snapshots, runs, failures, show_current TO podcast_py;
SELECT 'podcast_py 준비됨: 진짜 표는 읽기만, py 스키마에만 쓰기';
