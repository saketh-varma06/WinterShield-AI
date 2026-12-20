"use strict";
const $ = id => document.getElementById(id);
const state = { place: null, lat: null, lon: null, weather: null, reportLat: null, reportLon: null, unitF: false, originPlace: null, destPlace: null };
const T = c => c == null ? "—" : (state.unitF ? Math.round(c * 9 / 5 + 32) + "°F" : c + "°C");
const LEVEL_COLOR = { Low: "#34d399", Moderate: "#fbbf24", High: "#fb923c", Severe: "#f87171" };

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}
const esc = s => String(s ?? "").replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* ---------- tabs ---------- */
document.querySelectorAll(".tab").forEach(t => t.onclick = () => {
  document.querySelectorAll(".tab,.panel").forEach(e => e.classList.remove("active"));
  t.classList.add("active"); $("tab-" + t.dataset.tab).classList.add("active");
  if (t.dataset.tab === "reports") loadReports();
  if (t.dataset.tab === "checkins") loadCheckins();
  if (t.dataset.tab === "analytics") loadAnalytics();
  setTimeout(() => map.invalidateSize(), 60);
});

/* ---------- map ---------- */
const map = L.map("map").setView([30, 10], 2);
const osmTiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  { attribution: "© OpenStreetMap contributors", maxZoom: 19 }).addTo(map);
let tileFallbackDone = false;
osmTiles.on("tileerror", () => {  // OSM tile policy block -> Esri fallback, no key
  if (tileFallbackDone) return;
  tileFallbackDone = true;
  map.removeLayer(osmTiles);
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    { attribution: "Tiles © Esri — Source: Esri, OpenStreetMap contributors", maxZoom: 19 }).addTo(map);
});
let placeMarker, routeLine;
const reportLayer = L.layerGroup().addTo(map);
const resourceLayer = L.layerGroup().addTo(map);
map.on("click", e => {
  state.reportLat = e.latlng.lat; state.reportLon = e.latlng.lng;
  $("repCoords").textContent = `Report location: ${e.latlng.lat.toFixed(3)}, ${e.latlng.lng.toFixed(3)} (stored rounded to ~1 km)`;
});

/* ---------- health / AWS badge ---------- */
api("/api/health").then(h => {
  const on = Object.entries(h.aws).filter(([, v]) => v).map(([k]) => k.toUpperCase());
  $("awsBadge").textContent = on.length ? "AWS: " + on.join(" · ") : "Local mode (SQLite) — AWS-ready";
  $("aboutStatus").textContent = `Backend: ${h.status} · storage: ${h.storage} · AWS configured: ${on.length ? on.join(", ") : "none (local mode, deployment documented)"} · checked ${new Date(h.time).toLocaleTimeString()}`;
}).catch(() => { $("awsBadge").textContent = "API offline"; $("aboutStatus").textContent = "Backend unreachable."; });
$("unitToggle").onchange = e => { state.unitF = e.target.checked; if (state.weather) renderWeather(state.weather); };
$("refreshBtn").onclick = () => { if (state.lat != null) loadWeather(state.lat, state.lon, state.place, true); };

/* ---------- search + weather ---------- */
async function search(q) {
  const { results } = await api("/api/geocode?q=" + encodeURIComponent(q));
  const box = $("searchResults");
  if (!results.length) { box.innerHTML = "<div>No places found</div>"; box.classList.remove("hidden"); return; }
  box.innerHTML = results.map((r, i) =>
    `<div data-i="${i}">${esc(r.name)} <small>${esc(r.admin1 || "")} ${esc(r.country || "")}</small></div>`).join("");
  box.classList.remove("hidden");
  box.querySelectorAll("div").forEach(d => d.onclick = () => {
    box.classList.add("hidden");
    const r = results[+d.dataset.i];
    loadWeather(r.latitude, r.longitude, `${r.name}${r.country ? ", " + r.country : ""}`);
  });
}
$("searchBtn").onclick = () => search($("searchInput").value.trim()).catch(e => alert(e.message));
$("searchInput").addEventListener("keydown", e => { if (e.key === "Enter") $("searchBtn").click(); });
document.querySelectorAll("[data-place]").forEach(b => b.onclick = async () => {
  const { results } = await api("/api/geocode?q=" + encodeURIComponent(b.dataset.place));
  if (results[0]) loadWeather(results[0].latitude, results[0].longitude,
    `${results[0].name}, ${results[0].country || ""}`);
});
$("locateBtn").onclick = () => navigator.geolocation
  ? navigator.geolocation.getCurrentPosition(
      p => loadWeather(p.coords.latitude, p.coords.longitude, "My location"),
      () => alert("Location permission denied — search a city instead."))
  : alert("Geolocation not supported in this browser.");

let hourlyChart;
async function loadWeather(lat, lon, place, refresh = false) {
  Object.assign(state, { lat, lon, place, reportLat: lat, reportLon: lon });
  $("dashEmpty").classList.add("hidden"); $("dashError").classList.add("hidden");
  $("dashLoading").classList.remove("hidden");
  try {
    const w = await api(`/api/weather?lat=${lat}&lon=${lon}&place=${encodeURIComponent(place)}${refresh ? "&refresh=true" : ""}`);
    state.weather = w; renderWeather(w);
  } catch (e) {
    $("dashError").textContent = e.message; $("dashError").classList.remove("hidden");
  } finally { $("dashLoading").classList.add("hidden"); }
}

function drawGauge(score, level) {
  const c = $("gauge").getContext("2d");
  c.clearRect(0, 0, 220, 140);
  c.lineWidth = 16; c.lineCap = "round";
  c.strokeStyle = "#16305c"; c.beginPath(); c.arc(110, 115, 88, Math.PI, 2 * Math.PI); c.stroke();
  c.strokeStyle = LEVEL_COLOR[level];
  c.beginPath(); c.arc(110, 115, 88, Math.PI, Math.PI + Math.PI * score / 100); c.stroke();
}

function renderWeather(w) {
  $("dashContent").classList.remove("hidden");
  const { risk, current: cur } = w;
  $("placeName").textContent = state.place;
  $("riskScore").textContent = risk.score;
  $("riskLevel").textContent = risk.level + " risk";
  $("riskLevel").style.color = LEVEL_COLOR[risk.level];
  $("condition").textContent = `${risk.icon || ""} ${risk.condition}`;
  $("sourceMeta").textContent = `Source: ${w.source} · observed ${w.observed_at.replace("T", " ")} (${w.location.timezone}) · fetched ${new Date(w.fetched_at).toLocaleTimeString()}`;
  drawGauge(risk.score, risk.level);
  const stat = (v, label) => `<div class="stat"><b>${v ?? "—"}</b><span>${label}</span></div>`;
  $("stats").innerHTML =
    stat(T(cur.temperature_c), "Temperature") + stat(T(cur.feels_like_c), "Feels like") +
    stat(cur.wind_kmh + " km/h", "Wind") + stat(cur.gust_kmh + " km/h", "Gusts") +
    stat(cur.precipitation_mm + " mm", "Precipitation/h") + stat((cur.rainfall_mm ?? "—") + " mm", "Rainfall/h") +
    stat(cur.snowfall_cm + " cm", "Snowfall/h") +
    stat(cur.visibility_m != null ? Math.round(cur.visibility_m) + " m" : "n/a", "Visibility") +
    stat(cur.humidity_pct + "%", "Humidity");
  $("hazards").innerHTML = risk.hazards.length
    ? risk.hazards.map(h => `<span class="chip">⚠ ${esc(h)}</span>`).join("")
    : `<span class="chip ok">No major hazards detected</span>`;
  $("factors").innerHTML = risk.factors.map(f => `
    <div class="factor-card ${risk.top_contributor === f.key ? "top" : ""}">
      <div style="display:flex;justify-content:space-between"><b>${esc(f.factor)}</b>
      <span class="tag">weight ${f.weight}</span></div>
      ${f.available ? `<div class="big">${f.score}<small>/100</small></div>
      <div class="bar" style="height:8px;background:var(--bg2);border-radius:99px;overflow:hidden">
        <div style="height:100%;width:${f.score}%;background:linear-gradient(90deg,var(--ice2),var(--high))"></div></div>
      <small>contributes ${f.contribution} pts${risk.top_contributor === f.key ? " · biggest contributor" : ""}<br>${esc(f.detail)}</small>`
      : `<div class="big">n/a</div><small>${esc(f.detail)}</small>`}
    </div>`).join("");
  $("formulaMeta").textContent = `${risk.formula} · data completeness ${risk.data_completeness_pct}% · confidence ${risk.confidence}${risk.missing_factors.length ? " · missing: " + risk.missing_factors.join(", ") : ""}. ${risk.method}`;
  $("recs").innerHTML = risk.recommendations.map(r => `<li>${esc(r)}</li>`).join("");
  $("daily").innerHTML = w.daily.map(d => `<div class="day">
    <b>${new Date(d.date + "T12:00").toLocaleDateString(undefined, { weekday: "short" })}</b>
    <div style="font-size:1.3rem">${d.icon || ""}</div><small>${esc(d.condition)}</small><div>${T(Math.round(d.temp_min_c))} / ${T(Math.round(d.temp_max_c))}</div>
    <small>❄ ${d.snowfall_cm} cm · 💧 ${d.precipitation_mm} mm</small></div>`).join("");
  if (hourlyChart) hourlyChart.destroy();
  hourlyChart = new Chart($("hourlyChart"), {
    data: { labels: w.hourly_24h.map(h => h.time.slice(11, 16)), datasets: [
      { type: "line", label: "Temp °C", data: w.hourly_24h.map(h => h.temperature_c),
        borderColor: "#7dd3fc", tension: .35, yAxisID: "y" },
      { type: "bar", label: "Risk score", data: w.hourly_24h.map(h => h.risk_score),
        backgroundColor: w.hourly_24h.map(h => LEVEL_COLOR[h.risk_level] + "aa"), yAxisID: "y1" }] },
    options: { plugins: { legend: { labels: { color: "#93a9c9" } } },
      scales: { x: { ticks: { color: "#93a9c9", maxTicksLimit: 8 } },
        y: { ticks: { color: "#7dd3fc" } }, y1: { position: "right", min: 0, max: 100, ticks: { color: "#fb923c" } } } }
  });
  $("hourlyStrip").innerHTML = w.hourly_24h.map(h => `<div class="hour">
    <div>${h.time.slice(11, 16)}</div><div style="font-size:1.15rem">${h.icon || ""}</div>
    <b>${T(h.temperature_c)}</b><div class="level-${h.risk_level}">risk ${h.risk_score}</div>
    <small>${h.precipitation_probability ?? "—"}% precip</small></div>`).join("");
  if (placeMarker) placeMarker.remove();
  placeMarker = L.marker([state.lat, state.lon]).addTo(map)
    .bindPopup(`<b>${esc(state.place)}</b><br>${risk.condition}, ${cur.temperature_c}°C<br>Risk: ${risk.level} (${risk.score}/100)`).openPopup();
  map.setView([state.lat, state.lon], 9);
  $("resPlace").textContent = state.place;
  $("copilotContext").textContent = `Context: ${state.place} — ${risk.condition}, ${cur.temperature_c}°C, risk ${risk.level} (${risk.score}/100). Answers are grounded in this live data.`;
  loadReports();
}

/* ---------- journey ---------- */
function attachPicker(inputId, resultsId, stateKey) {
  let timer;
  $(inputId).addEventListener("input", e => {
    state[stateKey] = null;
    clearTimeout(timer);
    const q = e.target.value.trim();
    if (q.length < 3) { $(resultsId).classList.add("hidden"); return; }
    timer = setTimeout(async () => {
      try {
        const { results } = await api("/api/location?q=" + encodeURIComponent(q));
        const box = $(resultsId);
        box.innerHTML = results.map((r, i) =>
          `<div data-i="${i}">${esc(r.name)} <small>${esc(r.admin1 || "")} ${esc(r.country || "")}</small></div>`).join("")
          || "<div>No places found</div>";
        box.classList.remove("hidden");
        box.querySelectorAll("div[data-i]").forEach(d => d.onclick = () => {
          state[stateKey] = results[+d.dataset.i];
          $(inputId).value = `${state[stateKey].name}, ${state[stateKey].admin1 || state[stateKey].country || ""}`;
          box.classList.add("hidden");
        });
      } catch (_) { /* typing continues; submit will surface errors */ }
    }, 350);
  });
}
attachPicker("origin", "originResults", "originPlace");
attachPicker("destination", "destResults", "destPlace");
$("journeyForm").onsubmit = async e => {
  e.preventDefault();
  $("journeyLoading").classList.remove("hidden"); $("journeyError").classList.add("hidden");
  try {
    const j = await api("/api/journey/analyze", { method: "POST", body: JSON.stringify(
      { origin: state.originPlace || $("origin").value,
        destination: state.destPlace || $("destination").value }) });
    $("journeyResult").innerHTML = `
      <p><b>${esc(j.origin.name)} → ${esc(j.destination.name)}</b> · ${j.distance_km} km · ~${j.duration_min} min driving
      · Overall risk <b class="level-${j.overall.level}">${j.overall.level} (${j.overall.score}/100)</b>,
      worst at ${esc(j.overall.worst_point)}</p>
      ${j.overall.hazards.length ? `<div class="chips">${j.overall.hazards.map(h => `<span class="chip">⚠ ${esc(h)}</span>`).join("")}</div>` : ""}
      <table><tr><th>Point</th><th>Condition</th><th>Temp</th><th>Feels</th><th>Wind</th><th>Visibility</th><th>Risk</th></tr>
      ${j.points.map(p => `<tr><td>${esc(p.label)}</td><td>${p.icon || ""} ${esc(p.condition)}</td><td>${T(p.temperature_c)}</td>
        <td>${T(p.feels_like_c)}</td><td>${p.wind_kmh} km/h</td>
        <td>${p.visibility_m != null ? Math.round(p.visibility_m) + " m" : "n/a"}</td>
        <td class="level-${p.risk.level}"><b>${p.risk.level} ${p.risk.score}</b></td></tr>`).join("")}</table>
      <p><b>Departure comparison:</b> worst risk now ${j.departure_comparison.now_worst_score}/100 →
      in ~3h ${j.departure_comparison.plus_3h_worst_score}/100 (${esc(j.departure_comparison.trend)}).
      ${esc(j.departure_comparison.advice)}</p>
      <p class="meta">Highest-risk sampled segment: ${esc(j.highest_risk_segment.label)} ·
      journey saved (${esc(j.storage)}, id ${esc(j.saved_journey_id)}) · weather-based assessment only,
      no traffic/closure data.</p>
      <h4>Preparation checklist</h4><ul class="recs">${j.preparation.map(i => `<li>${esc(i)}</li>`).join("")}</ul>
      <p class="meta">Sources: ${j.sources.join(" · ")} · ${esc(j.note)}</p>`;
    if (routeLine) routeLine.remove();
    routeLine = L.polyline(j.geometry, { color: "#38bdf8", weight: 4 }).addTo(map);
    j.points.forEach(p => L.circleMarker([p.latitude, p.longitude],
      { color: LEVEL_COLOR[p.risk.level], radius: 8 })
      .addTo(map).bindPopup(`<b>${esc(p.label)}</b><br>${p.condition}, ${p.temperature_c}°C<br>Risk ${p.risk.level} (${p.risk.score})`));
    map.fitBounds(routeLine.getBounds(), { padding: [30, 30] });
  } catch (err) {
    $("journeyError").textContent = err.message; $("journeyError").classList.remove("hidden");
  } finally { $("journeyLoading").classList.add("hidden"); }
};

/* ---------- copilot ---------- */
document.querySelectorAll("#suggested .chip-btn").forEach(b =>
  b.onclick = () => { $("chatInput").value = b.textContent; $("chatForm").requestSubmit(); });
$("chatForm").onsubmit = async e => {
  e.preventDefault();
  const msg = $("chatInput").value.trim(); if (!msg) return;
  $("chatInput").value = "";
  $("chatLog").insertAdjacentHTML("beforeend", `<div class="msg user">${esc(msg)}</div>`);
  $("chatLog").insertAdjacentHTML("beforeend", `<div class="msg bot" id="chatLoading">Thinking from live conditions…</div>`);
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
  const context = state.weather ? { current: state.weather.current, risk: state.weather.risk } : {};
  try {
    const r = await api("/api/assistant/chat", { method: "POST", body: JSON.stringify(
      { message: msg, context, activity: $("chatActivity").value, lat: state.lat, lon: state.lon }) });
    $("chatLog").insertAdjacentHTML("beforeend",
      `<div class="msg bot">${esc(r.reply)}<small>${esc(r.engine)}</small></div>`);
  } catch (err) {
    $("chatLog").insertAdjacentHTML("beforeend", `<div class="msg bot">⚠ ${esc(err.message)}</div>`);
  } finally { document.getElementById("chatLoading")?.remove(); }
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
};

/* ---------- reports ---------- */
async function loadReports() {
  try {
    const { reports } = await api("/api/reports");
    $("reportList").innerHTML = reports.length ? reports.map(r => `
      <div class="item"><div class="row"><b>${esc(r.type.replace("_", " "))}</b>
        <span><span class="tag sev-${r.severity}">${r.severity}</span>
        <span class="tag">${esc(r.status)}</span></span></div>
        <div>${esc(r.description || "")}</div>
        <small class="meta">${esc(r.place || "")} · ${new Date(r.created_at).toLocaleString()} · ${r.confirmations} confirmations</small>
        <div><button class="ghost" onclick="confirmReport('${r.id}')">Confirm this hazard</button></div></div>`).join("")
      : "<p class='sub'>No community reports yet — be the first to report a hazard.</p>";
    reportLayer.clearLayers();
    reports.forEach(r => L.circleMarker([r.latitude, r.longitude],
      { color: r.severity === "high" ? "#f87171" : "#fbbf24", radius: 9 })
      .addTo(reportLayer).bindPopup(`<b>${esc(r.type.replace("_", " "))}</b> (${r.severity})<br>${esc(r.description)}<br><small>${esc(r.status)}</small>`));
  } catch (e) { $("reportList").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}
window.confirmReport = async id => { await api(`/api/reports/${id}/confirm`, { method: "POST" }); loadReports(); };
$("reportForm").onsubmit = async e => {
  e.preventDefault();
  if (state.reportLat == null) { $("reportMsg").innerHTML = "<p class='error'>Search a place or click the map first.</p>"; return; }
  try {
    await api("/api/reports", { method: "POST", body: JSON.stringify({
      type: $("repType").value, severity: $("repSeverity").value,
      place: $("repPlace").value, description: $("repDesc").value,
      latitude: state.reportLat, longitude: state.reportLon }) });
    $("reportMsg").innerHTML = "<p class='meta'>✅ Report submitted as unverified.</p>";
    loadReports();
  } catch (err) { $("reportMsg").innerHTML = `<p class="error">${esc(err.message)}</p>`; }
};

/* ---------- check-ins ---------- */
async function loadCheckins() {
  const { checkins, overdue_count } = await api("/api/checkins");
  $("overdueBadge").textContent = overdue_count + " overdue";
  $("overdueBadge").classList.toggle("hidden", !overdue_count);
  $("checkinList").innerHTML = checkins.length ? checkins.map(c => `
    <div class="item"><div class="row"><b>${esc(c.name)}</b>
      ${c.overdue ? `<span class="tag overdue">OVERDUE ${c.minutes_overdue} min</span>`
        : `<span class="tag">${c.status}</span>`}</div>
      <small class="meta">Due ${new Date(c.due_at).toLocaleString()} · contact: ${esc(c.trusted_contact || "—")}</small>
      <div>${esc(c.note || "")}</div>
      ${c.status === "pending" ? `<button class="ghost" onclick="completeCheckin('${c.id}')">Mark safe / complete</button>` : ""}
    </div>`).join("") : "<p class='sub'>No check-ins yet.</p>";
}
window.completeCheckin = async id => { await api(`/api/checkins/${id}/complete`, { method: "POST" }); loadCheckins(); };
$("checkinForm").onsubmit = async e => {
  e.preventDefault();
  try {
    await api("/api/checkins", { method: "POST", body: JSON.stringify({
      name: $("ciName").value, trusted_contact: $("ciContact").value,
      due_in_hours: parseFloat($("ciHours").value), note: $("ciNote").value,
      notify_consent: $("ciConsent").checked }) });
    $("checkinMsg").innerHTML = "<p class='meta'>✅ Check-in created.</p>"; loadCheckins();
  } catch (err) { $("checkinMsg").innerHTML = `<p class="error">${esc(err.message)}</p>`; }
};
$("alertOverdueBtn").onclick = async () => {
  const r = await api("/api/checkins/alert-overdue", { method: "POST" });
  $("checkinMsg").innerHTML = `<p class="meta">${r.alerted
    ? `📨 SNS alert sent for ${r.alerted} overdue check-in(s).`
    : esc(r.note || r.sns?.reason || "No alert sent.")}</p>`;
};

/* ---------- resources ---------- */
$("loadResources").onclick = async () => {
  if (state.lat == null) { $("resError").textContent = "Search a place first."; $("resError").classList.remove("hidden"); return; }
  $("resLoading").classList.remove("hidden"); $("resError").classList.add("hidden");
  try {
    const r = await api(`/api/resources?lat=${state.lat}&lon=${state.lon}`);
    const icon = { hospital: "🏥", police: "👮", fire_station: "🚒" };
    $("resourceList").innerHTML = (r.resources.length ? r.resources.map(x => `
      <div class="item"><div class="row"><b>${icon[x.type] || "📍"} ${esc(x.name)}</b>
      <span class="tag">${x.distance_km} km</span></div>
      <small class="meta">${esc(x.type.replace("_", " "))}${x.address ? " · " + esc(x.address) : ""}${x.phone ? " · ☎ " + esc(x.phone) : ""}</small></div>`).join("")
      : "<p class='sub'>No mapped facilities found within 12 km in OpenStreetMap.</p>") +
      `<p class="meta">Source: ${esc(r.source)} · fetched ${new Date(r.fetched_at).toLocaleTimeString()} · ${esc(r.note)}</p>`;
    resourceLayer.clearLayers();
    r.resources.forEach(x => L.marker([x.latitude, x.longitude]).addTo(resourceLayer)
      .bindPopup(`<b>${esc(x.name)}</b><br>${esc(x.type)} · ${x.distance_km} km`));
  } catch (e) {
    $("resError").textContent = e.message; $("resError").classList.remove("hidden");
  } finally { $("resLoading").classList.add("hidden"); }
};

/* ---------- analytics ---------- */
let reportChart;
async function loadAnalytics() {
  const a = await api("/api/analytics");
  $("analyticsMeta").textContent =
    `${a.reports_total} reports · ${a.assessments_total} risk assessments · avg risk ${a.average_risk_score ?? "—"} · ${a.checkins_overdue} overdue check-ins · generated ${new Date(a.generated_at).toLocaleTimeString()}`;
  if (reportChart) reportChart.destroy();
  reportChart = new Chart($("reportChart"), { type: "doughnut",
    data: { labels: Object.keys(a.reports_by_type),
      datasets: [{ data: Object.values(a.reports_by_type),
        backgroundColor: ["#38bdf8", "#f87171", "#fbbf24", "#a78bfa", "#34d399", "#fb923c", "#93a9c9"] }] },
    options: { plugins: { legend: { labels: { color: "#e8f2ff" } } } } });
  $("assessmentList").innerHTML = a.recent_assessments.length ? a.recent_assessments.map(x => `
    <div class="item"><div class="row"><b>${esc(x.place || x.latitude + ", " + x.longitude)}</b>
    <span class="level-${x.level}"><b>${x.level} ${x.score}</b></span></div>
    <small class="meta">${esc(x.condition)} · ${x.temperature_c}°C · ${new Date(x.created_at).toLocaleString()}</small></div>`).join("")
    : "<p class='sub'>No assessments yet — search a place on the dashboard.</p>";
}
loadReports();
