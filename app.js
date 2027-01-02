// app.js: data.json 하나를 읽어 화면을 그린다. DB 에는 붙지 않는다.
"use strict";

const $ = (id) => document.getElementById(id);
let chart = null;

// 사람이 쓴 문자열(채널 이름 등)을 화면에 넣기 전에 HTML 로 해석되지 않게 바꾼다
function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function kpi(label, value, cls = "", sub = "") {
  return `<div class="card kpi"><div class="label">${esc(label)}</div><div class="value ${cls}">${esc(value)}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>`;
}

function drawKpis(s) {
  $("kpis").innerHTML =
    kpi("모은 채널", `${s.channels}개`) +
    kpi("날짜별 기록", `${s.snapshot_rows}행`, "", `${s.first_day} ~ ${s.last_day}`) +
    kpi("마지막 수집", s.last_run ?? "-", s.last_run_ok === false ? "bad" : "") +
    kpi("타이머 실행 연속 합격", `${s.streak}회`, s.streak > 0 ? "ok" : "bad", `08:30·20:30 자동 실행 ${s.timer_runs}회 기준, 손으로 돌린 실행 제외`);
}

function drawRuns(runs) {
  // 검색어가 20개라 칸으로 늘어놓지 않는다. 실행마다 합계를 적고, 10개를 못 채운 검색어만 이름을 적는다
  const head = `<tr><th>시각 (KST)</th><th>수집기</th><th class="num">검색어</th><th class="num">찾은 채널</th><th class="num">새 채널</th><th>10개보다 적게 온 검색어</th><th>결과</th></tr>`;
  const body = runs.map((r) => {
    const terms = Object.entries(r.terms);
    const sum = (key) => terms.reduce((n, [, x]) => n + x[key], 0);
    const few = terms.filter(([, x]) => x.status !== "ok" || x.found < 10)
      .map(([t, x]) => `<span class="${x.status === "ok" ? "" : "bad"}">${esc(t)} ${x.found}개${x.status === "ok" ? "" : ` (${esc(x.status)})`}</span>`).join(", ");
    const source = (r.source === "python" ? "Python" : "bash") + (r.timer ? "" : " (손으로)");
    const result = r.ok ? `<td class="ok">합격</td>` : r.complete === false ? `<td class="sub">일부만</td>` : `<td class="bad">문제</td>`;
    return `<tr><td>${esc(r.at)}</td><td>${source}</td><td class="num">${terms.length}개</td><td class="num">${sum("found")}</td><td class="num">${sum("inserted")}</td><td class="few">${few || `<span class="sub">없음</span>`}</td>${result}</tr>`;
  }).join("");
  $("runs").innerHTML = head + body;
}

function drawChart(channel) {
  $("chart-title").textContent = `날짜별 에피소드 수: ${channel.title}`;
  const byDate = Object.fromEntries(channel.points.map((p) => [p.date, p.episodes]));
  const labels = [];
  const end = new Date(channel.points[channel.points.length - 1].date + "T00:00:00Z");
  for (let d = new Date(channel.points[0].date + "T00:00:00Z"); d <= end; d.setUTCDate(d.getUTCDate() + 1)) {
    labels.push(d.toISOString().slice(0, 10));
  }
  const values = labels.map((d) => byDate[d] ?? null);
  if (chart) chart.destroy();
  chart = new Chart($("chart"), {
    type: "line",
    data: { labels, datasets: [{ label: "에피소드 수", data: values, borderColor: "#2f6fd6", backgroundColor: "#2f6fd6", tension: 0, pointRadius: 3, spanGaps: true }] },
    options: {
      plugins: { legend: { display: false } },
      scales: { y: { ticks: { precision: 0 } } },
    },
  });
}

function drawGrowth(growth, series) {
  const byId = Object.fromEntries(series.map((c) => [c.id, c]));
  $("growth").innerHTML =
    `<tr><th>채널</th><th>검색어</th><th class="num">늘어난 수</th><th>기준일</th></tr>` +
    growth.map((c, i) => `<tr data-id="${esc(c.id)}" class="${i === 0 ? "sel" : ""}"><td class="title">${esc(c.title)}</td><td>${esc(c.term)}</td><td class="num">+${c.added}</td><td>${esc(c.since)}</td></tr>`).join("");
  $("growth").querySelectorAll("tr[data-id]").forEach((row) => {
    row.addEventListener("click", () => {
      $("growth").querySelectorAll("tr").forEach((r) => r.classList.remove("sel"));
      row.classList.add("sel");
      drawChart(byId[row.dataset.id]);
    });
  });
  if (growth.length) drawChart(byId[growth[0].id]);
}

function change(row) {
  if (row.before == null) return `<span class="new">새로</span>`;
  const d = row.before - row.pos; // 숫자가 작을수록 위. 올라가면 +
  if (d > 0) return `<span class="up">▲${d}</span>`;
  if (d < 0) return `<span class="down">▼${-d}</span>`;
  return `<span class="sub">-</span>`;
}

function drawRanks(ranks) {
  $("ranks").innerHTML = ranks.map((r) => `
    <div>
      <h2>${esc(r.term)} <span class="sub">${esc(r.base)} → ${esc(r.date)}</span></h2>
      <table>${r.rows.map((x) => `<tr><td class="num">${x.pos}</td><td>${esc(x.title)}</td><td class="num">${change(x)}</td></tr>`).join("")}</table>
    </div>`).join("");
}

async function main() {
  try {
    const res = await fetch("data.json", { cache: "no-store" });
    if (!res.ok) throw new Error(`data.json ${res.status}`);
    const data = await res.json();
    $("meta").textContent = `아이튠즈 검색 결과를 하루 2번(08:30, 20:30 KST) 모아 PostgreSQL에 쌓는 개인 프로젝트 · 이 화면을 만든 시각 ${data.generated_at} KST`;
    drawKpis(data.summary);
    drawRuns(data.runs);
    drawGrowth(data.growth, data.series);
    drawRanks(data.ranks);
  } catch (err) {
    $("meta").textContent = `데이터를 못 불러왔습니다: ${err.message}`;
  }
}

main();
