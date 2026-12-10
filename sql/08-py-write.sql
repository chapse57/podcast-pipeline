-- 08 (12/10): Python 판으로 교체 준비. podcast_py가 진짜 표에 "넣기"만 할 수 있게.
-- 지우기(DELETE)·비우기(TRUNCATE)·표 바꾸기는 계속 막혀 있다. 고치기(UPDATE)는 스냅샷 표만
-- (같은 날 다시 돌리면 그날 행을 마지막 값으로 바꾸는 규칙 때문).
begin;
grant insert on public.shows, public.failures, public.runs, public.show_snapshots to podcast_py;
grant update on public.show_snapshots to podcast_py;
commit;
