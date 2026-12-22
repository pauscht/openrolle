"use strict";

console.log("app.js loaded");

const $ = (id) => document.getElementById(id);
const nf1 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

let route = null;
let state = null;
let settings = null;
let ws = null;
let phase = "idle"; // idle | riding | paused | finished
let projected = null; // track in metres (x east, y north), computed once per route
let hrData = { current: null, history: [], connected: false, maxHr: 190 }; // HR tracker

// ---- grade colours: down / <3 / 3–6 / 6–9 / >9 % -------------------------------
function gradeVar(g) {
  if (g < -0.5) return "--g-down";
  if (g < 3) return "--g-flat";
  if (g < 6) return "--g-easy";
  if (g < 9) return "--g-hard";
  return "--g-steep";
}
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---- websocket ---------------------------------------------------------------
function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => showBanner(null);
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
  ws.onclose = () => {
    showBanner("Keine Verbindung zum OpenRolle-Server. Läuft „uv run openrolle“? Neuer Versuch in 2 s …", true);
    setTimeout(connect, 2000);
  };
}
const send = (msg) => ws && ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify(msg));

function handle(msg) {
  switch (msg.type) {
    case "hello":
      route = msg.route;
      projected = null;
      $("route-title").textContent = route.name;
      applySettings(msg.settings);
      state = msg.state;
      setPhase(msg.phase);

      // Update all device statuses from hello message
      if (msg.trainer) updateDeviceStatus("trainer", msg.trainer.connected, msg.trainer.name);
      if (msg.hr) updateDeviceStatus("hr", msg.hr.connected, msg.hr.name);
      if (msg.cadence) updateDeviceStatus("cadence", msg.cadence.connected, msg.cadence.name);

      renderState();
      break;
    case "state":
      state = msg;
      renderState();
      break;
    case "status":
      setPhase(msg.phase);
      break;
    case "settings":
      applySettings(msg.settings);
      break;
    case "trainer_status":
      updateDeviceStatus("trainer", msg.connected, msg.name);
      break;
    case "hr_status":
      updateDeviceStatus("hr", msg.connected, msg.name);
      break;
    case "cadence_status":
      updateDeviceStatus("cadence", msg.connected, msg.name);
      break;
  }
}

// ---- controls ----------------------------------------------------------------
$("start").onclick = () => send({ type: "start" });
$("pause").onclick = () => send({ type: "pause" });
$("resume").onclick = () => send({ type: "resume" });
$("end").onclick = () => {
  if (phase !== "paused" && phase !== "finished") return;
  const s = state || { distance_m: 0, elapsed_s: 0 };
  $("end-summary").textContent =
    `${nf2.format(Math.min(s.distance_m, route ? route.length_m : Infinity) / 1000)} km in ${fmtTime(s.elapsed_s)}`;
  $("end-dialog").showModal();
};
$("end-discard").onclick = () => {
  $("end-dialog").close();
  send({ type: "end" });
};
$("end-cancel").onclick = () => $("end-dialog").close();

document.querySelectorAll("[data-mode]").forEach((btn) => {
  btn.onclick = () => send({ type: "settings", mode: btn.dataset.mode });
});
$("ftp").onchange = () => send({ type: "settings", ftp_w: Number($("ftp").value) });
$("manual").oninput = () => {
  $("manual-value").textContent = `${$("manual").value} W`;
  send({ type: "settings", manual_power_w: Number($("manual").value) });
};

function applySettings(s) {
  settings = s;
  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.setAttribute("aria-pressed", String(btn.dataset.mode === s.mode));
  });
  if (document.activeElement !== $("ftp")) $("ftp").value = s.ftp_w;
  if (document.activeElement !== $("manual")) {
    $("manual").value = s.manual_power_w;
    $("manual-value").textContent = `${s.manual_power_w} W`;
  }
  const auto = s.mode === "auto";
  $("manual").disabled = auto;
  $("slider-field").classList.toggle("is-disabled", auto);
  $("ftp").disabled = !auto;
  $("ftp-field").classList.toggle("is-disabled", !auto);
  $("hint").textContent = auto
    ? `Das Programm tritt für dich: ${Math.round(s.ftp_w * 0.65)} W in der Ebene (65 % FTP), bergauf bis ${Math.round(s.ftp_w * 0.95)} W, bergab weniger.`
    : "Du bestimmst die Leistung mit dem Regler. Bergauf wirst du langsamer, bergab schneller.";
}

const PHASES = ["idle", "riding", "paused", "finished"];

function setPhase(p) {
  if (!PHASES.includes(p)) {
    // Page and server don't match (e.g. server still running older code).
    phase = "idle";
    ["pause", "resume", "end"].forEach((id) => ($(id).hidden = true));
    $("start").hidden = false;
    showBanner("Seite und Server passen nicht zusammen. Bitte den Server neu starten (Ctrl+C, dann „uv run openrolle“) und die Seite neu laden.", true);
    return;
  }
  phase = p;
  $("start").hidden = p !== "idle";
  $("pause").hidden = p !== "riding";
  $("resume").hidden = p !== "paused";
  $("end").hidden = p === "idle";
  // Ending is only possible after pausing or at the finish line.
  $("end").disabled = p === "riding";
  $("end").title = p === "riding" ? "Erst pausieren, dann beenden" : "";
  $("end-cancel").textContent = p === "finished" ? "Zurück" : "Weiter pausieren";
  if (p === "idle") {
    state = null;
    renderState();
    if ($("end-dialog").open) $("end-dialog").close();
  }
  showBanner({ paused: "Pausiert. Fahrzeit und Distanz stehen still.", finished: "Ziel erreicht." }[p] || null);
}

function showBanner(text, error = false) {
  const b = $("banner");
  b.hidden = !text;
  b.textContent = text || "";
  b.classList.toggle("error", error);
}

// ---- rendering ---------------------------------------------------------------
function fmtTime(s) {
  const t = Math.floor(s);
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const sec = String(t % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

function renderState() {
  const s = state || { grade: 0, target_grade: 0, power_w: 0, speed_kmh: 0, cadence_rpm: 0, elapsed_s: 0, distance_m: 0 };
  $("grade").innerHTML = `${nf1.format(s.grade)}<small>%</small>`;
  $("grade").style.setProperty("--grade-color", `var(${gradeVar(s.grade)})`);
  $("target").textContent = Math.abs(s.target_grade - s.grade) > 0.05
    ? `Strecke: ${nf1.format(s.target_grade)} %, Trainer regelt nach`
    : `Strecke: ${nf1.format(s.target_grade)} %`;
  $("power").innerHTML = `${s.power_w}<small>W</small>`;
  $("speed").innerHTML = `${nf1.format(s.speed_kmh)}<small>km/h</small>`;
  $("cadence").innerHTML = `${Math.round(s.cadence_rpm)}<small>U/min</small>`;
  $("elapsed").textContent = fmtTime(s.elapsed_s);
  if (route) {
    const d = Math.min(s.distance_m, route.length_m);
    $("progress").textContent = `${nf2.format(d / 1000)} von ${nf2.format(route.length_m / 1000)} km`;
  }
  renderHeartRate();
  drawProfile();
  drawMap();
}

// ---- heart rate display -------------------------------------------------------
const HR_ZONES = {
  rest: { name: "Ruhe", min: 0, max: 0.6, color: "zone-rest" },
  easy: { name: "Leichte Zone", min: 0.6, max: 0.7, color: "zone-easy" },
  threshold: { name: "Schwelle", min: 0.7, max: 0.85, color: "zone-threshold" },
  vo2: { name: "VO₂max", min: 0.85, max: 0.95, color: "zone-vo2" },
  anaerobic: { name: "Anaerobes Training", min: 0.95, max: 1.0, color: "zone-anaerobic" }
};

function getHrZone(hr, maxHr) {
  if (!hr) return null;
  const pct = hr / maxHr;
  for (const [, zone] of Object.entries(HR_ZONES)) {
    if (pct >= zone.min && pct < zone.max) return zone;
  }
  return HR_ZONES.anaerobic;
}

function renderHeartRate() {
  const hr = hrData.current;
  const maxHr = hrData.maxHr;
  const connected = hrData.connected;

  const currentEl = $("hrf-current");
  const unitEl = $("hrf-unit");
  const zoneNameEl = $("hrf-zone-name");
  const zoneBarEl = $("hrf-zone-fill");
  const markerEl = $("hrf-zone-marker");
  const percentEl = $("hrf-zone-percent");
  const trendEl = $("hrf-trend");

  if (!connected || hr === null) {
    currentEl.textContent = "—";
    currentEl.className = "hrf-bpm zone-disconnected";
    zoneNameEl.textContent = "Sensor nicht verbunden";
    percentEl.textContent = "—";
    trendEl.textContent = "—";
    markerEl.style.left = "0%";
    zoneBarEl.style.width = "0%";
    return;
  }

  const zone = getHrZone(hr, maxHr);
  const pct = hr / maxHr;
  const pctPercent = Math.round(pct * 100);

  // Update HR value and color
  currentEl.textContent = Math.round(hr);
  currentEl.className = `hrf-bpm ${zone.color}`;

  // Update zone name
  zoneNameEl.textContent = zone.name;

  // Update zone bar
  const fillWidth = pctPercent;
  zoneBarEl.style.width = `${fillWidth}%`;
  markerEl.style.left = `${fillWidth}%`;
  percentEl.textContent = `${pctPercent}% der maximalen HR`;

  // Calculate trend
  const history = hrData.history;
  if (history.length >= 2) {
    const prev = history[history.length - 2];
    const curr = history[history.length - 1];
    const diff = curr - prev;
    const arrow = diff > 2 ? "↗" : diff < -2 ? "↘" : "→";
    const absChange = Math.abs(diff);
    trendEl.textContent = `${arrow} ${absChange > 0 ? '+' : ''}${diff.toFixed(0)} BPM (letzte 2 Min)`;
  } else {
    trendEl.textContent = "Trend wird berechnet…";
  }
}

function updateHeartRate(bpm) {
  hrData.current = bpm;
  hrData.history.push(bpm);
  // Keep last 120 samples (2 min at ~1 sample/sec)
  if (hrData.history.length > 120) {
    hrData.history.shift();
  }
  renderHeartRate();
}

function setHrConnected(connected, maxHr = 190) {
  hrData.connected = connected;
  if (maxHr) hrData.maxHr = maxHr;
  if (!connected) {
    hrData.current = null;
    hrData.history = [];
  }
  renderHeartRate();
}

function setupCanvas(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

// ---- map: route line + blue position dot ----------------------------------
function projectTrack() {
  const t = route.track;
  const lat0 = (Math.min(...t.map((p) => p[0])) + Math.max(...t.map((p) => p[0]))) / 2;
  const kx = 111195 * Math.cos((lat0 * Math.PI) / 180);
  return t.map(([lat, lon, d]) => ({ x: lon * kx, y: lat * 111195, d }));
}

function positionAt(pts, d) {
  if (d <= pts[0].d) return pts[0];
  for (let i = 1; i < pts.length; i++) {
    if (d <= pts[i].d) {
      const a = pts[i - 1];
      const b = pts[i];
      const f = (d - a.d) / (b.d - a.d || 1);
      return { x: a.x + f * (b.x - a.x), y: a.y + f * (b.y - a.y), d };
    }
  }
  return pts[pts.length - 1];
}

function drawMap() {
  if (!route || !route.track || route.track.length < 2) return;
  projected = projected || projectTrack();
  const { ctx, w, h } = setupCanvas($("map"));
  const pts = projected;

  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 24;
  const spanX = maxX - minX || 1;
  const spanY = maxY - minY || 1;
  // Fit the track into a box (left, top, width, height); north is up.
  const fit = (bw, bh) => {
    const scale = Math.min((bw - 2 * pad) / spanX, (bh - 2 * pad) / spanY);
    return { scale, ox: (bw - spanX * scale) / 2, oy: (bh - spanY * scale) / 2, bh };
  };
  // The elevation inset sits in the bottom-right corner: keep the track out from under it.
  const inset = $("profile").parentElement;
  const overlay = inset && getComputedStyle(inset).position === "absolute";
  const iw = overlay ? inset.offsetWidth || 0 : 0;
  const ih = overlay ? inset.offsetHeight || 0 : 0;
  let f = fit(w, h);
  const hidden = (g) => pts.some((p) => {
    const px = g.ox + (p.x - minX) * g.scale;
    const py = g.bh - g.oy - (p.y - minY) * g.scale;
    return px > w - iw - 8 && py > h - ih - 8;
  });
  if (iw && hidden(f)) {
    const left = fit(w - iw - 8, h);
    const above = fit(w, h - ih - 8);
    f = left.scale >= above.scale ? left : above;
  }
  const sx = (x) => f.ox + (x - minX) * f.scale;
  const sy = (y) => f.bh - f.oy - (y - minY) * f.scale;

  const ridden = state ? Math.min(state.distance_m, route.length_m) : 0;
  const line = (until, color, width) => {
    ctx.beginPath();
    let started = false;
    for (const p of pts) {
      if (p.d > until) break;
      started ? ctx.lineTo(sx(p.x), sy(p.y)) : ctx.moveTo(sx(p.x), sy(p.y));
      started = true;
    }
    const end = positionAt(pts, until);
    ctx.lineTo(sx(end.x), sy(end.y));
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.stroke();
  };
  line(route.length_m, css("--track"), 6);
  if (ridden > 0) line(ridden, css("--track-done"), 6);

  // start and finish
  const dot = (p, r, fill, ring) => {
    ctx.beginPath();
    ctx.arc(sx(p.x), sy(p.y), r, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (ring) {
      ctx.lineWidth = ring;
      ctx.strokeStyle = css("--card");
      ctx.stroke();
    }
  };
  dot(pts[0], 6, css("--g-flat"), 2);
  dot(pts[pts.length - 1], 6, css("--g-steep"), 2);

  // you are here: blue dot with white ring and soft halo
  const me = positionAt(pts, ridden);
  ctx.globalAlpha = 0.18;
  dot(me, 20, css("--dot"));
  ctx.globalAlpha = 1;
  ctx.shadowColor = "rgba(0, 0, 0, 0.25)";
  ctx.shadowBlur = 4;
  dot(me, 9, "#ffffff");
  ctx.shadowColor = "transparent";
  dot(me, 6.5, css("--dot"));
}

function drawProfile() {
  if (!route) return;
  const { ctx, w, h } = setupCanvas($("profile"));

  const pad = { l: 0, r: 0, t: 4, b: 0 };
  const elev = route.profile.map((p) => p[1]);
  const minE = Math.floor((Math.min(...elev) - 10) / 10) * 10;
  const maxE = Math.ceil((Math.max(...elev) + 10) / 10) * 10;
  const x = (d) => pad.l + (d / route.length_m) * (w - pad.l - pad.r);
  const y = (e) => pad.t + (1 - (e - minE) / (maxE - minE)) * (h - pad.t - pad.b);
  const elevAt = (d) => {
    const p = route.profile;
    for (let i = 1; i < p.length; i++) {
      if (d <= p[i][0]) {
        const f = (d - p[i - 1][0]) / (p[i][0] - p[i - 1][0] || 1);
        return p[i - 1][1] + f * (p[i][1] - p[i - 1][1]);
      }
    }
    return p[p.length - 1][1];
  };

  // filled sections, coloured by grade; ridden part at full strength
  const ridden = state ? Math.min(state.distance_m, route.length_m) : 0;
  for (const [start, end, grade] of route.grades) {
    const color = css(gradeVar(grade));
    for (const [from, to, alpha] of [[start, Math.min(end, ridden), 1], [Math.max(start, ridden), end, 0.35]]) {
      if (to <= from) continue;
      ctx.beginPath();
      ctx.moveTo(x(from), y(minE));
      const n = Math.max(2, Math.ceil((to - from) / 25));
      for (let i = 0; i <= n; i++) {
        const d = from + ((to - from) * i) / n;
        ctx.lineTo(x(d), y(elevAt(d)));
      }
      ctx.lineTo(x(to), y(minE));
      ctx.closePath();
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;

  // outline
  ctx.beginPath();
  route.profile.forEach(([d, e], i) => (i ? ctx.lineTo(x(d), y(e)) : ctx.moveTo(x(d), y(e))));
  ctx.strokeStyle = css("--ink-soft");
  ctx.lineWidth = 1;
  ctx.stroke();

  // rider marker
  const rx = x(ridden);
  const ry = y(elevAt(ridden));
  ctx.strokeStyle = css("--rider");
  ctx.lineWidth = 1.5;
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(rx, pad.t);
  ctx.lineTo(rx, y(minE));
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.arc(rx, ry, 7, 0, Math.PI * 2);
  ctx.fillStyle = css("--dot");
  ctx.fill();
  ctx.lineWidth = 3;
  ctx.strokeStyle = css("--surface");
  ctx.stroke();
}

// ---- device management -------------------------------------------------------
const devices = {
  trainer: { connected: false, name: "Trainer", devices: [] },
  hr: { connected: false, name: "Herzfrequenz", devices: [] },
  cadence: { connected: false, name: "Drehzahl", devices: [] },
};

function updateDeviceStatus(type, connected, name) {
  if (!devices[type]) return;
  devices[type].connected = connected;
  devices[type].name = name || devices[type].name;

  const btn = $(`${type}-status`);
  btn.classList.toggle("connected", connected);
  btn.classList.toggle("disconnected", !connected);

  const infoStatus = $(`${type}-info-status`);
  const infoDevice = $(`${type}-info-device`);
  if (infoStatus) infoStatus.textContent = connected ? "✓ Verbunden" : "✗ Getrennt";
  if (infoDevice) infoDevice.textContent = connected ? name : "-";
}

// Tab switching
document.querySelectorAll(".tab-button").forEach((btn) => {
  btn.onclick = () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab-button").forEach((b) => {
      b.setAttribute("aria-selected", String(b.dataset.tab === tab));
    });
    document.querySelectorAll(".device-tab").forEach((t) => {
      t.classList.toggle("active", t.id === `${tab}-tab`);
    });
  };
});

// Device button opens dialog
document.querySelectorAll(".device-dot").forEach((btn) => {
  btn.onclick = () => {
    const tab = btn.dataset.device;
    document.querySelector(`[data-tab="${tab}"]`).click();
    $("devices-dialog").showModal();
  };
});

$("devices-close-btn").onclick = () => $("devices-dialog").close();

// Scan and connect for each device type
["trainer", "hr", "cadence"].forEach((type) => {
  const scanBtn = $(`${type}-scan-btn`);
  const disconnectBtn = $(`${type}-disconnect-btn`);
  const devicesContainer = $(`${type}-devices`);

  if (scanBtn) {
    scanBtn.onclick = async () => {
      scanBtn.disabled = true;
      devicesContainer.innerHTML = "<p style='padding: 12px; color: var(--ink-soft);'>Suche...</p>";
      try {
        const endpoint = {
          trainer: "/api/scan-trainers",
          hr: "/api/scan-hr-monitors",
          cadence: "/api/scan-cadence-sensors",
        }[type];
        const res = await fetch(endpoint, { method: "POST" });
        const data = await res.json();
        devices[type].devices = data.devices || [];
        renderDeviceList(type);
      } catch (err) {
        devicesContainer.innerHTML = `<p style='padding: 12px; color: var(--g-steep);'>Fehler beim Scannen</p>`;
      } finally {
        scanBtn.disabled = false;
      }
    };
  }

  if (disconnectBtn) {
    disconnectBtn.onclick = () => {
      send({ type: `disconnect_${type}` });
    };
  }
});

function renderDeviceList(type) {
  const container = $(`${type}-devices`);
  const devList = devices[type].devices;
  if (devList.length === 0) {
    container.innerHTML = "<p style='padding: 12px; color: var(--ink-soft);'>Keine Geräte gefunden</p>";
    return;
  }
  // Device names come from BLE advertisements, which anyone nearby can set,
  // so build the list with DOM nodes and textContent instead of innerHTML.
  container.replaceChildren(...devList.map((dev) => {
    const row = document.createElement("div");
    row.style.cssText = "padding: 12px; border-bottom: 1px solid var(--rule); cursor: pointer;";
    row.addEventListener("click", () => connectDevice(type, dev.address));
    const name = document.createElement("strong");
    name.textContent = dev.name ?? "";
    const meta = document.createElement("small");
    meta.style.color = "var(--ink-soft)";
    meta.textContent = `${dev.address ?? ""} ${dev.rssi ? `(${dev.rssi} dBm)` : ""}`;
    row.append(name, document.createElement("br"), meta);
    return row;
  }));
}

function connectDevice(type, address) {
  send({ type: `connect_${type}`, address });
}

window.addEventListener("resize", () => { drawProfile(); drawMap(); });
connect();
renderState();

// ---- mock heart rate data for demo (remove when real HR data available) -----
setHrConnected(true, 190);
let mockHrInterval;
let mockHrValue = 70;
function startMockHr() {
  mockHrInterval = setInterval(() => {
    if (phase === "riding" && state) {
      // Simulate HR response to power output
      const powerRatio = (state.power_w || 0) / 400; // assume ~400W max for simulation
      const targetHr = 65 + powerRatio * 115; // 65 to 180 BPM range based on power
      mockHrValue = mockHrValue * 0.9 + targetHr * 0.1 + (Math.random() - 0.5) * 1; // smooth response
    } else if (phase === "paused") {
      mockHrValue = Math.max(60, mockHrValue * 0.96); // slow recovery
    } else {
      mockHrValue = Math.max(60, mockHrValue * 0.95); // resting
    }
    updateHeartRate(mockHrValue);
  }, 1000);
}
startMockHr();
