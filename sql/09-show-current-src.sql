-- 09 (12/10): show_current가 src='server'만 보던 것을 'first-seen'만 빼고 전부 보게.
-- Python 판(src='python')으로 바꿔도 "최근 값"이 멈추지 않게 하려는 것. 칸 이름·순서는 그대로.
begin;
create or replace view public.show_current as
 select s.trackid, s.title, s.searchterm,
        s.episodes as episodes_first,
        (s.savedat at time zone 'Asia/Seoul')::date as first_saved,
        l.episodes as episodes_now,
        l.snap_date as last_seen,
        l.release_date as last_release
   from public.shows s
   left join lateral (
     select n.episodes, n.snap_date, n.release_date
       from public.show_snapshots n
      where n.trackid = s.trackid and n.src <> 'first-seen'
      order by n.snap_date desc, n.fetched_at desc
      limit 1) l on true;
commit;
