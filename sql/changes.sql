-- changes.sql : 어제와 오늘 스냅샷을 비교해 에피소드 수가 달라진 채널을 보여 준다. 읽기만 한다.
SELECT t.term, left(t.title, 30) AS title, y.episodes AS yesterday, t.episodes AS today, t.episodes - y.episodes AS diff
FROM show_snapshots t
JOIN show_snapshots y ON y.trackid = t.trackid AND y.term = t.term AND y.snap_date = t.snap_date - 1
WHERE t.snap_date = (SELECT max(snap_date) FROM show_snapshots WHERE src <> 'first-seen')
  AND t.episodes <> y.episodes
ORDER BY diff DESC, title;
