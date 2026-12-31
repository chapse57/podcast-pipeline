-- 11 (12/31): 공개 페이지(podcast.lampasworks.com)의 기록을 옮겨 담는 자리. python/pull_site.py 가 넣는다.
-- 몇 번을 돌려도 같은 결과. id 는 원본(Cloudflare D1)의 번호 그대로다. at 은 원본에 적힌 시각.
-- visit 은 페이지를 열 때마다 새로 만드는 임시 번호, n 은 그 안의 순서.
-- events 와 searches 가 n 을 이어 쓰므로 두 표를 합쳐야 1, 2, 3 으로 이어진다.
begin;
create schema if not exists site;

create table if not exists site.events (
  id     bigint primary key,
  at     timestamptz not null,
  visit  text not null,
  n      integer not null,
  event  text not null,      -- visit 들어옴 / open 질문을 누름 / play 재생
  target text not null,      -- open 의 apple:번호 는 방송 제목을 눌러 애플 팟캐스트로 넘어간 것
  sec    integer,            -- play 에서 누른 시각(초)
  unique (visit, n)
);
create table if not exists site.searches (
  id     bigint primary key,
  at     timestamptz not null,
  visit  text not null,
  n      integer not null,
  q      text not null,      -- 검색한 말
  hits   integer not null,   -- 나온 결과 개수
  unique (visit, n)
);
create table if not exists site.reports (
  id      bigint primary key,
  at      timestamptz not null,
  kind    text not null,     -- wrong 소개가 틀렸어요 / note 적어 준 설명 / miss 결과가 없던 검색어(12/31 까지)
  episode bigint,
  body    text
);
-- 가져온 기록. 새 줄이 0인 날과 아예 안 돈 날을 구분한다
create table if not exists site.pulls (
  id       bigint generated always as identity primary key,
  ran_at   timestamptz not null default now(),
  tbl      text not null,
  new_rows integer not null,
  total    bigint,           -- 가져온 뒤 이 표의 줄 수
  problem  text              -- 비어 있으면 정상
);

-- 넣기와 읽기만. 고치기와 지우기는 막아 둔다
grant usage on schema site to podcast_py;
grant select, insert on site.events, site.searches, site.reports, site.pulls to podcast_py;
commit;
