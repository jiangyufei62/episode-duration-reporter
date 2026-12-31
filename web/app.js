"use strict";

const byId = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="reporter-token"]').content;
const form = byId("settings-form");
const inputs = [...form.querySelectorAll("input")];
const tabs = byId("tabs");
const search = byId("search");
const table = byId("result-table");
const dialog = byId("row-dialog");
const progress = byId("progress");
const reportViews = [
  ["Episode 明细", "list"], ["每天按任务统计", "calendar"], ["采集员每日总计", "person"],
  ["场景累计", "chart"], ["异常清单", "issue"],
];
const rowDetails = new Set(["Episode 明细", "异常清单"]);
const episodeColumns = [
  ["日期"], ["任务"], ["采集员"], ["Episode"], ["状态"], ["原始视频时长", "时长"],
  ["计时视频相对路径", "计时视频"], ["核对视频相对路径", "核对视频"],
];
const perPage = 20;
const statusFilter = byId("episode-filter");

let busy = true;
let picking = false;
let exporting = false;
let currentJob;
let report;
let activeTab = "Episode 明细";
let page = 1;
let episodeStatus = "";

async function request(url, data) {
  const options = {headers: {"X-Reporter-Token": token}};
  if (data !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("无法连接本机服务，请确认启动窗口仍在运行。");
  }
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error || "操作失败，请重试。");
  }
  return response;
}

async function api(url, data) {
  return (await request(url, data)).json();
}

function setStatus(message, error = false) {
  const status = byId("status");
  status.textContent = message;
  status.classList.toggle("error", error);
}

function syncControls() {
  inputs.forEach((input) => { input.disabled = busy || exporting; });
  byId("browse").disabled = busy || picking || exporting;
  byId("scan").disabled = busy || picking || exporting;
  byId("export").disabled = !report || busy || exporting;
}

function selectTab(name) {
  activeTab = name;
  page = 1;
  search.value = "";
  episodeStatus = "";
  statusFilter.hidden = name !== "Episode 明细";
  for (const button of statusFilter.children) {
    button.setAttribute("aria-pressed", String(button.dataset.status === episodeStatus));
  }
  byId("report-heading").textContent = name;
  for (const button of tabs.children) {
    button.setAttribute("aria-current", String(button.dataset.view === name));
  }
  renderTable();
}

for (const [name, kind] of reportViews) {
  const button = document.createElement("button");
  const icon = document.createElement("span");
  icon.className = "nav-icon";
  icon.dataset.kind = kind;
  icon.setAttribute("aria-hidden", "true");
  button.type = "button";
  button.dataset.view = name;
  button.append(icon, name);
  button.setAttribute("aria-current", String(name === activeTab));
  button.addEventListener("click", () => selectTab(name));
  tabs.append(button);
}

function setEmpty(title, description) {
  byId("empty-title").textContent = title;
  byId("empty-description").textContent = description;
}

function renderTrend(days) {
  const chart = byId("trend-bars");
  const empty = byId("trend-empty");
  chart.replaceChildren();
  chart.hidden = !days.length;
  empty.hidden = days.length > 0;
  if (!days.length) {
    empty.textContent = report ? "此范围内没有计入的视频" : "扫描后按采集日显示";
    return;
  }
  const max = Math.max(...days.map(({seconds}) => seconds));
  for (const {day, seconds, duration} of days) {
    const point = document.createElement("li");
    const bar = document.createElement("meter");
    const label = document.createElement("time");
    point.title = `${day} · ${duration}`;
    bar.className = "trend-meter";
    bar.min = 0;
    bar.max = max;
    bar.value = seconds;
    bar.setAttribute("aria-label", `${day} 有效时长 ${duration}`);
    label.dateTime = day;
    label.textContent = day.slice(5);
    point.append(bar, label);
    chart.append(point);
  }
}

function updateReport(nextReport) {
  report = nextReport;
  boardReport = undefined;
  byId("scene-board").replaceChildren();
  for (const metric of ["duration", "tasks", "included", "issues"]) {
    byId(metric).textContent = report?.[metric] ?? "—";
  }
  byId("scope").textContent = report
    ? `${report.scope} · 识别 ${report.episodes} 条 Episode，计入 ${report.included} 条`
    : "按任务、日期和采集员查看已计入的原始视频。";
  renderTrend(report?.trend ?? []);
  const issues = byId("open-issues");
  issues.disabled = !report;
  issues.classList.toggle("has-issues", Boolean(report?.issues));
  byId("empty").hidden = Boolean(report);
  byId("report-content").hidden = !report;
  byId("record-count").hidden = !report;
  selectTab(report && !report.episodes && report.issues ? "异常清单" : "Episode 明细");
  syncControls();
}

function showDetails(headers, row) {
  const list = byId("row-fields");
  const episode = row[headers.indexOf("Episode")];
  byId("row-heading").textContent = episode ? "Episode 明细" : "异常明细";
  list.replaceChildren();
  const priority = ["Episode", "异常说明", "原因", "状态", "原始视频时长", "计时视频相对路径", "核对视频相对路径"];
  for (const name of new Set([...priority, ...headers])) {
    const index = headers.indexOf(name);
    if (index < 0 || row[index] == null || row[index] === "") continue;
    const term = document.createElement("dt");
    const value = document.createElement("dd");
    term.textContent = name;
    value.textContent = row[index];
    if (name.includes("路径")) value.className = "path";
    list.append(term, value);
  }
  dialog.showModal();
}

function sceneNode(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function sceneRows(index) {
  const rows = [];
  for (const scene of report.sceneDistribution) {
    const parts = scene.parts.filter(part => index === -1 || part.index === index);
    if (!parts.length) continue;
    rows.push({
      name: scene.name, parts,
      seconds: parts.reduce((sum, part) => sum + part.seconds, 0),
      duration: index === -1 ? scene.duration : parts[0].duration,
      latest: parts.reduce((day, part) => part.latest > day ? part.latest : day, ""),
    });
  }
  return rows.sort((a, b) => b.seconds - a.seconds);
}

function drawDistribution(chart, rows, name) {
  const heading = sceneNode("div", "", "dist-heading");
  heading.append(sceneNode("b", name + " · 场景时长分布"),
    sceneNode("small", "时长降序 · 最近采集日"));
  const list = sceneNode("div", "", "dist-list");
  const max = rows[0]?.seconds || 1;
  for (const row of rows) {
    const line = sceneNode("div", "", "dist-row");
    const track = sceneNode("div", "", "dist-track");
    const breakdown = [];
    for (const part of row.parts) {
      const segment = sceneNode("span", "", "tone-" + part.index);
      segment.style.width = (100 * part.seconds / max) + "%";
      track.append(segment);
      breakdown.push(report.sceneParts[part.index].name + "  " + part.duration + "  ·  " + part.latest);
    }
    line.title = breakdown.join("\n");
    line.append(sceneNode("span", row.name), track, sceneNode("b", row.duration),
      sceneNode("time", row.latest));
    list.append(line);
  }
  if (!rows.length) list.append(sceneNode("p", "该类型暂无有效采集记录"));
  chart.replaceChildren(heading, list);
  if (rows.length > 10) {
    const toggle = sceneNode("button", "查看全部 " + rows.length + " 个场景", "rank-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    list.classList.add("top-ten");
    toggle.onclick = () => {
      const limited = list.classList.toggle("top-ten");
      toggle.setAttribute("aria-expanded", String(!limited));
      toggle.textContent = limited ? "查看全部 " + rows.length + " 个场景" : "仅看前 10 名";
    };
    chart.append(toggle);
  }
}

function sceneDonut(total, tiles) {
  const panel = sceneNode("section", "", "scene-share");
  const ring = sceneNode("div", "", "share-ring");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("aria-hidden", "true");
  const base = document.createElementNS(ns, "circle");
  base.setAttribute("cx", "50");
  base.setAttribute("cy", "50");
  base.setAttribute("r", "42");
  base.setAttribute("pathLength", "100");
  svg.append(base);
  const center = sceneNode("button");
  center.type = "button";
  center.title = "查看全部场景";
  center.append(sceneNode("small", "总时长"), sceneNode("b", report.duration));
  center.onclick = () => tiles[0].click();
  ring.append(svg, center);
  panel.append(sceneNode("b", "数据类型占比"), ring);
  let offset = 0;
  report.sceneParts.forEach(({name, seconds, duration}, index) => {
    const share = total ? 100 * seconds / total : 0;
    const legend = sceneNode("button", "", "share-key tone-" + index);
    legend.type = "button";
    legend.append(sceneNode("span", name), sceneNode("b", share.toFixed(1) + "%"));
    legend.onclick = () => tiles[index + 1].click();
    panel.append(legend);
    if (!share) return;
    const arc = base.cloneNode();
    arc.classList.add("tone-" + index);
    arc.setAttribute("stroke-dasharray", share + " 100");
    arc.setAttribute("stroke-dashoffset", -offset);
    const title = document.createElementNS(ns, "title");
    title.textContent = name + " · " + duration;
    arc.append(title);
    arc.onclick = legend.onclick;
    svg.append(arc);
    offset += share;
  });
  return panel;
}

let boardReport;
function renderSceneBoard(sheet) {
  const board = byId("scene-board");
  board.hidden = sheet.name !== "场景累计";
  if (board.hidden || boardReport === report) return;
  boardReport = report;
  const total = report.sceneParts.reduce((sum, part) => sum + part.seconds, 0);
  const tiles = [];
  const chart = sceneNode("div", "", "distribution");
  const dates = sceneNode("div", "", "scene-dates");
  const range = report.firstDay ? report.firstDay + " 至 " + report.trend.at(-1).day : "暂无有效数据";
  dates.append(sceneNode("b", "采集范围  " + range), sceneNode("span", "扫描时间  " + report.scannedAt));
  board.replaceChildren(dates);
  const metrics = [{name: "全部场景", duration: report.duration}, ...report.sceneParts];
  metrics.forEach(({name, duration, seconds}, i) => {
    const index = i - 1;
    const tile = sceneNode("button", "", i ? "scene-tile tone-" + index : "scene-tile overall");
    tile.type = "button";
    const rows = sceneRows(index);
    const latest = rows.reduce((day, row) => row.latest > day ? row.latest : day, "");
    let note = report.included + " 条有效记录";
    if (i) {
      const percent = total ? seconds / total * 100 : 0;
      note = "占比 " + percent.toFixed(1) + "%";

    }
    tile.append(sceneNode("span", name), sceneNode("strong", duration),
      sceneNode("small", rows.length + " 个场景 · " + note),
      sceneNode("small", "最近采集  " + (latest || "—")));
    tile.setAttribute("aria-pressed", String(i === 0));
    tile.onclick = () => {
      tiles.forEach(btn => btn.setAttribute("aria-pressed", String(btn === tile)));
      drawDistribution(chart, rows, name);
    };
    tiles.push(tile);
    board.append(tile);
    if (!i) drawDistribution(chart, rows, name);
  });
  const charts = sceneNode("div", "", "scene-charts");
  charts.append(sceneDonut(total, tiles), chart);
  board.append(charts);
}

function renderTable() {
  const sheet = report?.sheets.find(({name}) => name === activeTab);
  if (!sheet) return;
  renderSceneBoard(sheet);
  const hasDetails = rowDetails.has(sheet.name);
  const displayColumns = sheet.name === "Episode 明细"
    ? episodeColumns.map(([name, label]) => ({name, label: label || name, index: sheet.headers.indexOf(name)}))
    : sheet.headers.map((name, index) => ({name, label: name, index}));
  const head = document.createElement("tr");
  const labels = displayColumns.map(({label}) => label);
  const columns = hasDetails ? ["明细", ...labels] : labels;
  for (const name of columns) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = name;
    head.append(cell);
  }
  table.tHead.replaceChildren(head);
  const keyword = search.value.trim().toLowerCase();
  const statusColumn = sheet.headers.indexOf("状态");
  const rows = sheet.rows.filter((row) => (
    (!episodeStatus || row[statusColumn] === episodeStatus)
    && (!keyword || row.some((value) => String(value ?? "").toLowerCase().includes(keyword)))
  ));
  const pages = Math.max(1, Math.ceil(rows.length / perPage));
  page = Math.min(page, pages);
  const fragment = document.createDocumentFragment();
  for (const row of rows.slice((page - 1) * perPage, page * perPage)) {
    const line = document.createElement("tr");
    if (hasDetails) {
      const cell = line.insertCell();
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary row-action";
      button.textContent = "查看";
      button.addEventListener("click", () => showDetails(sheet.headers, row));
      cell.append(button);
    }
    for (const {name, index} of displayColumns) {
      const value = row[index];
      const cell = line.insertCell();
      const text = document.createElement("span");
      text.textContent = value ?? "—";
      if (name === "状态") text.className = value === "异常" ? "tag warning" : "tag";
      else if (name.includes("时长") || name === "计入条数") text.className = "number";
      else if (value && name.endsWith("视频相对路径")) {
        text.textContent = value.split(/[\\/]/).pop();
        text.title = value;
      }
      else if (String(value ?? "").length > 22) {
        text.className = "cell-overflow";
        text.title = value;
      }
      cell.append(text);
    }
    fragment.append(line);
  }
  if (!rows.length) {
    const line = document.createElement("tr");
    const cell = line.insertCell();
    cell.colSpan = columns.length;
    cell.className = "no-rows";
    cell.textContent = keyword || episodeStatus ? "没有匹配的记录" : "本表没有记录";
    fragment.append(line);
  }
  table.tBodies[0].replaceChildren(fragment);
  const count = keyword || episodeStatus ? `匹配 ${rows.length} 条` : `共 ${sheet.count} 条`;
  const limited = sheet.count > sheet.rows.length;
  byId("record-count").textContent = limited ? `${count} · 仅预览前 ${sheet.rows.length} 条` : count;
  byId("pagination").hidden = pages === 1;
  byId("page-number").textContent = `${page} / ${pages}`;
  byId("previous").disabled = page === 1;
  byId("next").disabled = page === pages;
}

async function followScan(id) {
  currentJob = id;
  progress.hidden = false;
  progress.removeAttribute("value");
  setEmpty("正在扫描", "扫描完成后，这里会显示 Episode 明细和统计结果。");
  while (true) {
    const result = await api(`/api/scan/${id}`);
    if (result.state === "ready") {
      updateReport(result.report);
      setStatus(result.message || "扫描完成。");
      return;
    }
    if (result.state === "error") throw new Error(result.message || "扫描失败。");
    if (result.total) {
      progress.max = result.total;
      progress.value = result.done;
      setStatus(`正在核对视频 ${result.done} / ${result.total}`);
    } else {
      setStatus("正在查找 Episode…");
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

function resetForEditedSettings() {
  if (!report) return;
  setEmpty("请重新扫描", "扫描设置已修改。");
  updateReport(undefined);
  setStatus("");
}

form.addEventListener("input", resetForEditedSettings);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || picking || exporting) return;
  busy = true;
  updateReport(undefined);
  setEmpty("正在扫描", "正在检查扫描目录和视频设置。");
  setStatus("正在检查设置…");
  try {
    const settings = Object.fromEntries(inputs.map((input) => [input.name, input.value]));
    const {id} = await api("/api/scan", settings);
    await followScan(id);
  } catch (error) {
    setEmpty("扫描未完成", "核对扫描设置后再试。");
    setStatus(error.message, true);
  } finally {
    busy = false;
    progress.hidden = true;
    syncControls();
  }
});

byId("browse").addEventListener("click", async () => {
  picking = true;
  syncControls();
  const root = byId("root");
  const previousStatus = byId("status").textContent;
  setStatus("请在系统窗口选择文件夹。");
  try {
    const {path} = await api("/api/folder", {initial: root.value});
    if (path && path !== root.value) {
      root.value = path;
      resetForEditedSettings();
      setStatus("");
    } else {
      setStatus(previousStatus);
    }
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    picking = false;
    syncControls();
  }
});

byId("export").addEventListener("click", async () => {
  exporting = true;
  syncControls();
  setStatus("正在生成 Excel…");
  try {
    const response = await request(`/api/scan/${currentJob}/report`);
    const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1];
    const url = URL.createObjectURL(await response.blob());
    const download = document.createElement("a");
    download.href = url;
    download.download = filename || "episode-duration-report.xlsx";
    document.body.append(download);
    download.click();
    download.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    setStatus("Excel 已生成，请在浏览器下载记录中查看。");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    exporting = false;
    syncControls();
  }
});

search.addEventListener("input", () => { page = 1; renderTable(); });
statusFilter.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-status]");
  if (!button) return;
  episodeStatus = button.dataset.status;
  page = 1;
  for (const item of statusFilter.children) {
    item.setAttribute("aria-pressed", String(item === button));
  }
  renderTable();
});
byId("open-issues").addEventListener("click", () => {
  selectTab("异常清单");
  byId("report-heading").scrollIntoView({block: "nearest"});
});
byId("previous").addEventListener("click", () => { page -= 1; renderTable(); });
byId("next").addEventListener("click", () => { page += 1; renderTable(); });

async function initialize() {
  syncControls();
  try {
    const {settings, job, message} = await api("/api/settings");
    for (const input of inputs) input.value = settings[input.name];
    if (job) await followScan(job);
    else if (message) setStatus(message, true);
  } catch (error) {
    setEmpty("无法加载数据", "确认本机服务正在运行，再尝试扫描。");
    setStatus(error.message, true);
  } finally {
    busy = false;
    progress.hidden = true;
    syncControls();
  }
}

initialize();
