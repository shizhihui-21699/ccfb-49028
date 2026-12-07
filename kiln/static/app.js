/* 装窑助手前端：原生 JS，无框架、无第三方依赖 */
"use strict";

let config = null;
let placements = [];                 // [{pieceId, layer, col, row}]
let selectedPieceId = null;

const $ = (sel) => document.querySelector(sel);
const atmLabel = { reduction: "还原", oxidation: "氧化", neutral: "中性", oxid: "氧化" };
const atmClass = { reduction: "reduction", oxidation: "oxidation", neutral: "neutral", oxid: "oxidation" };

// ---------------- 基础工具 ----------------

function pieceById(id) { return config.pieces.find((p) => p.id === id); }
function glazeOf(piece) { return config.glazes[piece.glaze]; }
const slotKey = (l, c, r) => `${l}-${c}-${r}`;

function findPlacement(l, c, r) {
  return placements.find((p) => p.layer === l && p.col === c && p.row === r);
}

function isTall(piece) { return piece.height >= config.kiln.tallThresholdCm; }

function slotOffset(l, r) {
  return config.kiln.layerOffsets[l] + config.kiln.rowOffsets[r];
}

function fmtOffset(v) { return (v > 0 ? "+" : "") + v + "℃"; }

function fmtMin(min) {
  const m = Math.round(min);
  const h = Math.floor(m / 60);
  const rest = m % 60;
  return h > 0 ? `${h}h${rest ? rest + "m" : ""}` : `${rest}m`;
}

function yuan(v) { return "¥" + v.toLocaleString("zh-CN"); }

function toast(msg) {
  const el = document.createElement("div");
  el.textContent = msg;
  el.style.cssText =
    "position:fixed;top:18px;left:50%;transform:translateX(-50%);" +
    "background:#b3382c;color:#fff;padding:9px 18px;border-radius:8px;" +
    "font-size:13px;z-index:99;box-shadow:0 4px 14px rgba(0,0,0,.2)";
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 2600);
}

// 高件封堵的窑位（依据当前摆位实时计算）
function blockedSet() {
  const blocked = new Set();
  for (const pl of placements) {
    const piece = pieceById(pl.pieceId);
    if (isTall(piece) && pl.layer < config.kiln.layers - 1) {
      blocked.add(slotKey(pl.layer + 1, pl.col, pl.row));
    }
  }
  return blocked;
}

function layerWeights() {
  const w = new Array(config.kiln.layers).fill(0);
  for (const pl of placements) w[pl.layer] += pieceById(pl.pieceId).weight;
  return w;
}

// ---------------- 渲染：坯件清单 ----------------

function renderPieces() {
  const host = $("#pieces-list");
  host.innerHTML = "";
  let placedValue = 0;
  let totalValue = 0;

  for (const piece of config.pieces) {
    totalValue += piece.value;
    const placed = placements.some((p) => p.pieceId === piece.id);
    if (placed) placedValue += piece.value;

    const atm = glazeOf(piece).atm;
    const card = document.createElement("div");
    card.className = "piece-card" + (placed ? " placed" : "") +
      (selectedPieceId === piece.id ? " selected" : "");
    card.draggable = !placed;
    card.dataset.pieceId = piece.id;
    card.dataset.atm = atm;
    card.innerHTML = `
      <div class="pname">${piece.name}</div>
      <div class="pmeta">
        <span class="tag ${atm}">${glazeOf(piece).name}·${atmLabel[atm]}</span>
        ${isTall(piece) ? '<span class="tag tall">高件</span>' : ""}
        <span>${piece.weight}kg</span><span>高${piece.height}cm</span>
        <span>${yuan(piece.value)}</span>
      </div>`;

    card.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/plain", piece.id);
      e.dataTransfer.effectAllowed = "move";
    });
    card.addEventListener("click", () => {
      if (placed) return;
      selectedPieceId = selectedPieceId === piece.id ? null : piece.id;
      renderPieces();
    });
    host.appendChild(card);
  }

  $("#pieces-summary").textContent =
    `已装 ${placements.length}/${config.pieces.length} 件 · 货值 ${yuan(placedValue)}/${yuan(totalValue)}`;
}

// ---------------- 渲染：窑炉 ----------------

function renderKiln() {
  const host = $("#kiln");
  host.innerHTML = "";
  const blocked = blockedSet();
  const weights = layerWeights();
  const { layers, cols, rows, shelfCapacityKg } = config.kiln;

  for (let l = layers - 1; l >= 0; l--) {
    const layerEl = document.createElement("div");
    layerEl.className = "layer" + (weights[l] > shelfCapacityKg ? " overweight" : "");

    const head = document.createElement("div");
    head.className = "layer-head";
    head.innerHTML =
      `<span><b>第 ${l + 1} 层棚板</b>（层温差 ${fmtOffset(config.kiln.layerOffsets[l])}）</span>
       <span>承重 <b>${weights[l].toFixed(1)} / ${shelfCapacityKg}kg</b></span>`;
    layerEl.appendChild(head);

    const grid = document.createElement("div");
    grid.className = "shelf-grid";

    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        grid.appendChild(renderSlot(l, c, r, blocked));
      }
    }
    layerEl.appendChild(grid);
    host.appendChild(layerEl);
  }
}

function renderSlot(l, c, r, blocked) {
  const key = slotKey(l, c, r);
  const isBlocked = blocked.has(key);
  const pl = findPlacement(l, c, r);
  const slot = document.createElement("div");
  slot.className = "slot" + (isBlocked && !pl ? " blocked" : "");
  slot.dataset.slot = key;

  const off = slotOffset(l, r);
  const rowName = r === 0 ? "近火口" : r === config.kiln.rows - 1 ? "远火口" : "中火行";
  const badge = `<span class="offset-badge">${rowName} ${fmtOffset(off)}</span>`;

  if (pl) {
    const piece = pieceById(pl.pieceId);
    const atm = glazeOf(piece).atm;
    slot.dataset.atm = atm;
    slot.innerHTML = `${badge}
      <div class="placed-piece">
        <button class="remove" title="取出">×</button>
        <div class="pn">${piece.name}</div>
        <div class="pm">${piece.weight}kg · 高${piece.height}cm${isTall(piece) ? " · 高件" : ""}</div>
        <div class="pm">有效温偏 ${fmtOffset(off - (isTall(piece) ? config.kiln.tallTempPenalty : 0))}</div>
      </div>`;
    slot.querySelector(".remove").addEventListener("click", (e) => {
      e.stopPropagation();
      removePiece(piece.id);
    });
    slot.addEventListener("click", () => removePiece(piece.id));
  } else if (isBlocked) {
    slot.innerHTML = `${badge}<span class="blocked-label">下层高件封堵<br>禁止摆位</span>`;
  } else {
    slot.innerHTML = `${badge}<span>空位</span>`;
    slot.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      slot.classList.add("drag-over");
    });
    slot.addEventListener("dragleave", () => slot.classList.remove("drag-over"));
    slot.addEventListener("drop", (e) => {
      e.preventDefault();
      slot.classList.remove("drag-over");
      placePiece(e.dataTransfer.getData("text/plain"), l, c, r);
    });
    slot.addEventListener("click", () => {
      if (selectedPieceId) placePiece(selectedPieceId, l, c, r);
    });
  }
  return slot;
}

// ---------------- 摆位操作（本地镜像校验，后端为准） ----------------

function placePiece(pieceId, l, c, r) {
  const piece = pieceById(pieceId);
  if (!piece) return;
  if (placements.some((p) => p.pieceId === pieceId)) {
    toast("这件坯已经在窑里了");
    return;
  }
  if (findPlacement(l, c, r)) {
    toast("这个窑位已经有坯件");
    return;
  }
  if (blockedSet().has(slotKey(l, c, r))) {
    toast("该窑位被下层高件封堵，不能摆放");
    return;
  }
  const weights = layerWeights();
  if (weights[l] + piece.weight > config.kiln.shelfCapacityKg + 1e-9) {
    toast(`第 ${l + 1} 层会超重（${weights[l].toFixed(1)}+${piece.weight}kg > ${config.kiln.shelfCapacityKg}kg），已拦下；如要强行调整请改摆法`);
    return;
  }
  placements.push({ pieceId, layer: l, col: c, row: r });
  selectedPieceId = null;
  renderAll();
}

function removePiece(pieceId) {
  placements = placements.filter((p) => p.pieceId !== pieceId);
  selectedPieceId = null;
  renderAll();
}

function clearKiln() {
  placements = [];
  selectedPieceId = null;
  $("#errors").hidden = true;
  $("#result").hidden = true;
  $("#empty-state").hidden = false;
  renderAll();
}

function renderAll() {
  renderPieces();
  renderKiln();
}

// ---------------- 排产请求与结果渲染 ----------------

async function runEvaluate() {
  if (!placements.length) {
    toast("窑还是空的，先摆坯件");
    return;
  }
  const btn = $("#btn-run");
  btn.disabled = true;
  try {
    const resp = await fetch("/api/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ placements }),
    });
    const data = await resp.json();
    if (!data.ok) {
      renderErrors(data.errors);
    } else {
      renderResult(data);
    }
  } catch (err) {
    renderErrors([`网络/服务异常：${err.message}`]);
  } finally {
    btn.disabled = false;
  }
}

function renderErrors(errors) {
  $("#empty-state").hidden = true;
  $("#result").hidden = true;
  const box = $("#errors");
  box.hidden = false;
  box.innerHTML = "<b>摆位校验未通过，未出曲线：</b><ul>" +
    errors.map((e) => `<li>${e}</li>`).join("") + "</ul>";
}

function renderResult(data) {
  $("#errors").hidden = true;
  $("#empty-state").hidden = true;
  $("#result").hidden = false;

  $("#stat-setpoint").textContent = data.setpoint;
  $("#stat-atm").textContent = data.atmosphere.winnerLabel;
  $("#stat-total").textContent = fmtMin(data.curve.totalMin);
  const pct = (data.stats.coverageRatio * 100).toFixed(1);
  $("#stat-cover").textContent =
    `${yuan(data.stats.coveredValue)}（${pct}%）`;
  $("#stat-cover").title = `总货值 ${yuan(data.stats.totalValue)}`;

  renderAtmosphere(data.atmosphere);
  drawChart(data.curve, data.setpoint);
  renderSegments(data.curve.segments);
  renderWarnings(data.warnings);
}

function renderAtmosphere(atm) {
  const box = $("#atm-box");
  box.className = "atm-box " + atmClass[atm.winner];
  const loserIds = atm.winner === "reduction" ? atm.oxidationPieceIds : atm.reductionPieceIds;
  const loserNames = loserIds.map((id) => `《${pieceById(id).name}》`).join("、") || "无";
  box.innerHTML = `
    <b>本窑走${atm.winnerLabel}气氛</b>
    <div class="vs">
      <span>还原阵营（青釉/钧釉）：${yuan(atm.reductionValue)}</span>
      <span>氧化阵营（结晶/白釉）：${yuan(atm.oxidationValue)}</span>
    </div>
    <div>让步坯件：${loserNames}</div>
    <div class="reason">判定依据：${atm.reason}</div>`;
}

function renderSegments(segments) {
  const tbody = $("#seg-table tbody");
  tbody.innerHTML = segments.map((s) => {
    const dur = fmtMin(s.toMin - s.fromMin);
    const temp = s.fromTemp === s.toTemp
      ? `${s.fromTemp}℃ 恒温`
      : `${s.fromTemp}→${s.toTemp}℃`;
    return `<tr>
      <td>${s.name}</td>
      <td>${dur}<br><span class="hint">${fmtMin(s.fromMin)}–${fmtMin(s.toMin)}</span></td>
      <td>${temp}</td>
      <td><span class="atm-pill ${atmClass[s.atm]}">${atmLabel[s.atm]}</span></td>
      <td>${s.note}</td>
    </tr>`;
  }).join("");
}

function renderWarnings(warnings) {
  $("#warn-count").textContent = `共 ${warnings.length} 条`;
  $("#warnings").innerHTML = warnings
    .map((w) => `<li class="${w.level}">${w.text}</li>`)
    .join("");
}

// ---------------- 手写 SVG 曲线图 ----------------

function drawChart(curve, setpoint) {
  const svg = $("#chart");
  svg.innerHTML = "";
  const NS = "http://www.w3.org/2000/svg";
  const W = 640, H = 300, PAD = { l: 46, r: 14, t: 26, b: 38 };
  const plotW = W - PAD.l - PAD.r, plotH = H - PAD.t - PAD.b;

  const maxT = Math.max(...curve.points.map((p) => p.temp));
  const maxMin = curve.totalMin;
  const x = (min) => PAD.l + (min / maxMin) * plotW;
  const y = (temp) => PAD.t + plotH - (temp / (Math.ceil(maxT / 100) * 100)) * plotH;
  const yMax = Math.ceil(maxT / 100) * 100;

  const el = (tag, attrs) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  const colors = { reduction: "#3f6f9e", oxidation: "#c07a2b", neutral: "#5a6b76", oxid: "#c07a2b" };

  // 网格 + 温度轴
  for (let t = 0; t <= yMax; t += 200) {
    svg.appendChild(el("line", {
      x1: PAD.l, x2: W - PAD.r, y1: y(t), y2: y(t),
      stroke: "#ece2d3", "stroke-width": 1,
    }));
    const label = el("text", { x: PAD.l - 6, y: y(t) + 4, "text-anchor": "end", "font-size": 10, fill: "#8a7a68" });
    label.textContent = t;
    svg.appendChild(label);
  }

  // 时间轴（每 2 小时一格）
  for (let m = 0; m <= maxMin; m += 120) {
    const label = el("text", { x: x(m), y: H - PAD.b + 16, "text-anchor": "middle", "font-size": 10, fill: "#8a7a68" });
    label.textContent = fmtMin(m);
    svg.appendChild(label);
  }
  const axisX = el("text", { x: W - PAD.r, y: H - 6, "text-anchor": "end", "font-size": 11, fill: "#8a7a68" });
  axisX.textContent = "时间";
  svg.appendChild(axisX);
  const axisY = el("text", { x: 12, y: PAD.t - 10, "font-size": 11, fill: "#8a7a68" });
  axisY.textContent = "℃";
  svg.appendChild(axisY);

  // 设定温参考虚线
  svg.appendChild(el("line", {
    x1: PAD.l, x2: W - PAD.r, y1: y(setpoint), y2: y(setpoint),
    stroke: "#b5572d", "stroke-dasharray": "5 4", "stroke-width": 1,
  }));
  const spLabel = el("text", { x: W - PAD.r - 2, y: y(setpoint) - 4, "text-anchor": "end", "font-size": 10, fill: "#b5572d" });
  spLabel.textContent = `设定 ${setpoint}℃`;
  svg.appendChild(spLabel);

  // 按气氛着色的分段折线
  for (const seg of curve.segments) {
    const p0 = curve.points.find((p) => Math.abs(p.min - seg.fromMin) < 0.01);
    const p1 = curve.points.find((p) => Math.abs(p.min - seg.toMin) < 0.01);
    svg.appendChild(el("line", {
      x1: x(p0.min), y1: y(p0.temp), x2: x(p1.min), y2: y(p1.temp),
      stroke: colors[seg.atm], "stroke-width": 2.4,
    }));
    // 还原/氧化高温段在上方标注气氛
    if (seg.atm === "reduction" || (seg.atm === "oxid" && seg.fromTemp >= 900)) {
      const label = el("text", {
        x: (x(p0.min) + x(p1.min)) / 2,
        y: Math.min(y(p0.temp), y(p1.temp)) - 7,
        "text-anchor": "middle", "font-size": 10,
        fill: colors[seg.atm], "font-weight": 600,
      });
      label.textContent = atmLabel[seg.atm];
      svg.appendChild(label);
    }
  }

  // 拐点
  for (const p of curve.points) {
    svg.appendChild(el("circle", { cx: x(p.min), cy: y(p.temp), r: 2.6, fill: "#fff", stroke: "#7a5c3e", "stroke-width": 1 }));
  }
}

// ---------------- 启动 ----------------

async function init() {
  $("#btn-run").addEventListener("click", runEvaluate);
  $("#btn-clear").addEventListener("click", clearKiln);

  const resp = await fetch("/api/config");
  config = await resp.json();

  $("#policy-rules").innerHTML = config.policyRules.map((r) => `<li>${r}</li>`).join("");
  renderAll();
}

init().catch((err) => toast("初始化失败：" + err.message));
