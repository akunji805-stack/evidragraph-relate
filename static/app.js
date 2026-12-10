const COLORS = {
  Paper: "#38bdf8",
  Claim: "#a855f7",
  Evidence: "#22c55e",
  Method: "#f59e0b",
  Dataset: "#14b8a6",
  Topic: "#f472b6",
};

const RADII = {
  Paper: 16,
  Claim: 12,
  Evidence: 9,
  Method: 13,
  Dataset: 11,
  Topic: 14,
};

let mainViewer = null;
let subViewer = null;

function getByokSettings() {
  return {
    provider: sessionStorage.getItem("vg_provider") || "gemini",
    model: sessionStorage.getItem("vg_model") || "",
    apiKey: sessionStorage.getItem("vg_api_key") || "",
  };
}

function updateByokBadge() {
  const { provider, apiKey } = getByokSettings();
  document.getElementById("byok-status").textContent = apiKey
    ? `BYOK (${provider})`
    : "Zero-Key Mode";
}

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

function renderSafeMarkdown(rawText) {
  const lines = String(rawText || "").split(/\r?\n/);
  const out = [];
  let inList = false;

  const formatInline = (text) => {
    let s = esc(text);
    s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/\*(.+?)\*/g, "<em>$1</em>");
    s = s.replace(/\[([^\]]+\(\d{4}\)[^\]]*)\]/g, '<span class="cite-tag">[$1]</span>');
    return s;
  };

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
      continue;
    }
    if (trimmed.startsWith("### ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h3>${formatInline(trimmed.slice(4))}</h3>`);
    } else if (trimmed.startsWith("> ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<div class="quote-block">${formatInline(trimmed.slice(2))}</div>`);
    } else if (/^(\d+\.|-)\s+/.test(trimmed)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      const body = trimmed.replace(/^(\d+\.|-)\s+/, "");
      out.push(`<li>${formatInline(body)}</li>`);
    } else {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<p>${formatInline(trimmed)}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  return out.join("");
}

class ForceGraphCanvas {
  constructor(canvas, onSelectNode = null, tooltipEl = null) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.onSelectNode = onSelectNode;
    this.tooltipEl = tooltipEl;
    this.nodes = [];
    this.edges = [];
    this.nodeById = new Map();
    this.searchTerm = "";
    this.labelFilter = "ALL";
    this.selectedId = null;
    this.hoveredNode = null;
    this.dragNode = null;
    this.isPanning = false;
    this.pan = { x: 0, y: 0 };
    this.zoom = 1;
    this.lastMouse = { x: 0, y: 0 };
    this.animId = null;
    this._bindEvents();
    this.resize();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.width = Math.max(300, rect.width || 600);
    this.height = Math.max(260, rect.height || 400);
    this.canvas.width = this.width * dpr;
    this.canvas.height = this.height * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  resetView() {
    this.pan = { x: 0, y: 0 };
    this.zoom = 1;
    this.selectedId = null;
    this.searchTerm = "";
    const searchEl = document.getElementById("graph-search");
    if (searchEl) searchEl.value = "";
  }

  fitToView() {
    if (!this.nodes.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of this.nodes) {
      minX = Math.min(minX, n.x);
      maxX = Math.max(maxX, n.x);
      minY = Math.min(minY, n.y);
      maxY = Math.max(maxY, n.y);
    }
    const spanX = Math.max(120, maxX - minX + 120);
    const spanY = Math.max(120, maxY - minY + 120);
    this.zoom = Math.max(0.42, Math.min(1.8, Math.min(this.width / spanX, this.height / spanY)));
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    this.pan.x = (this.width / 2 - cx) * this.zoom;
    this.pan.y = (this.height / 2 - cy) * this.zoom;
  }

  setData(graphData) {
    this.resize();
    const rawNodes = graphData?.nodes || [];
    const rawRels = graphData?.relationships || [];
    const cx = this.width / 2;
    const cy = this.height / 2;

    this.nodes = rawNodes.map((n, i) => {
      const label = (n.labels && n.labels[0]) || "Node";
      const props = n.properties || {};
      const title =
        props.title || props.name || props.statement || props.quote || props.id || label;
      const angle = (i / Math.max(1, rawNodes.length)) * Math.PI * 2;
      const spread = 130 + (i % 5) * 42;
      return {
        id: n.id,
        label,
        shortTitle: String(title).slice(0, 30) + (String(title).length > 30 ? "..." : ""),
        fullTitle: String(title),
        raw: n,
        x: cx + Math.cos(angle) * spread + (Math.random() - 0.5) * 28,
        y: cy + Math.sin(angle) * spread + (Math.random() - 0.5) * 28,
        vx: 0,
        vy: 0,
        r: RADII[label] || 10,
        color: COLORS[label] || "#94a3b8",
      };
    });

    this.nodeById = new Map(this.nodes.map((n) => [n.id, n]));
    this.edges = rawRels
      .map((r) => ({
        id: r.id,
        type: r.type,
        source: this.nodeById.get(r.start_node),
        target: this.nodeById.get(r.end_node),
        raw: r,
      }))
      .filter((e) => e.source && e.target);

    this.ticks = 0;
    if (!this.animId) this._loop();
  }

  _toWorld(mx, my) {
    return {
      x: (mx - this.width / 2 - this.pan.x) / this.zoom + this.width / 2,
      y: (my - this.height / 2 - this.pan.y) / this.zoom + this.height / 2,
    };
  }

  _hitTest(mx, my) {
    const w = this._toWorld(mx, my);
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const n = this.nodes[i];
      const dx = w.x - n.x;
      const dy = w.y - n.y;
      if (dx * dx + dy * dy <= (n.r + 5) * (n.r + 5)) return n;
    }
    return null;
  }

  _bindEvents() {
    window.addEventListener("resize", () => this.resize());

    this.canvas.addEventListener("mousedown", (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      this.lastMouse = { x: mx, y: my };
      const hit = this._hitTest(mx, my);
      if (hit) {
        this.dragNode = hit;
        this.selectedId = hit.id;
        if (this.onSelectNode) this.onSelectNode(hit.raw, this.edges);
      } else {
        this.isPanning = true;
      }
    });

    this.canvas.addEventListener("mousemove", (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      if (this.dragNode) {
        const w = this._toWorld(mx, my);
        this.dragNode.x = w.x;
        this.dragNode.y = w.y;
        this.dragNode.vx = 0;
        this.dragNode.vy = 0;
        this.ticks = Math.min(this.ticks, 90);
      } else if (this.isPanning) {
        this.pan.x += mx - this.lastMouse.x;
        this.pan.y += my - this.lastMouse.y;
      } else {
        const hit = this._hitTest(mx, my);
        this.hoveredNode = hit;
        if (this.tooltipEl) {
          if (hit) {
            this.tooltipEl.classList.remove("hidden");
            this.tooltipEl.style.left = `${mx + 14}px`;
            this.tooltipEl.style.top = `${my + 14}px`;
            this.tooltipEl.innerHTML = `<strong style="color:${hit.color}">${esc(hit.label)}</strong><br/>${esc(hit.fullTitle)}`;
          } else {
            this.tooltipEl.classList.add("hidden");
          }
        }
      }
      this.lastMouse = { x: mx, y: my };
    });

    window.addEventListener("mouseup", () => {
      this.dragNode = null;
      this.isPanning = false;
    });

    this.canvas.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.1 : 0.9;
        this.zoom = Math.max(0.35, Math.min(2.8, this.zoom * factor));
      },
      { passive: false }
    );
  }

  _stepPhysics() {
    if (this.nodes.length === 0) return;
    const cx = this.width / 2;
    const cy = this.height / 2;
    const alpha = Math.max(0.04, 1 - this.ticks / 230);

    for (let i = 0; i < this.nodes.length; i++) {
      const a = this.nodes[i];
      for (let j = i + 1; j < this.nodes.length; j++) {
        const b = this.nodes[j];
        const dx = a.x - b.x;
        const dy = a.y - b.y;
        const dist2 = dx * dx + dy * dy + 0.1;
        if (dist2 > 50000) continue;
        const force = (1750 / dist2) * alpha;
        const dist = Math.sqrt(dist2);
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        a.vx += fx; a.vy += fy;
        b.vx -= fx; b.vy -= fy;
      }
    }

    for (const e of this.edges) {
      const dx = e.target.x - e.source.x;
      const dy = e.target.y - e.source.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const targetLen = e.type === "CONTRADICTS" || e.type === "SUPPORTS" ? 135 : 92;
      const force = (dist - targetLen) * 0.025 * alpha;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      e.source.vx += fx; e.source.vy += fy;
      e.target.vx -= fx; e.target.vy -= fy;
    }

    for (const n of this.nodes) {
      if (n === this.dragNode) continue;
      n.vx += (cx - n.x) * 0.004 * alpha;
      n.vy += (cy - n.y) * 0.004 * alpha;
      n.vx *= 0.82;
      n.vy *= 0.82;
      n.x += n.vx;
      n.y += n.vy;
    }
    this.ticks++;
  }

  _drawArrow(ctx, x1, y1, x2, y2, rTarget, color, width, labelText = "") {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const mx = (x1 + x2) / 2 - (dy / dist) * 14;
    const my = (y1 + y2) / 2 + (dx / dist) * 14;

    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.quadraticCurveTo(mx, my, x2, y2);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();

    const angle = Math.atan2(y2 - my, x2 - mx);
    const ax = x2 - Math.cos(angle) * (rTarget + 3);
    const ay = y2 - Math.sin(angle) * (rTarget + 3);
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.lineTo(ax - Math.cos(angle - 0.4) * 7, ay - Math.sin(angle - 0.4) * 7);
    ctx.lineTo(ax - Math.cos(angle + 0.4) * 7, ay - Math.sin(angle + 0.4) * 7);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();

    if (labelText) {
      ctx.font = "9.5px Inter, sans-serif";
      ctx.fillStyle = color;
      ctx.fillText(labelText, mx + 3, my - 3);
    }
  }

  _draw() {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, this.width, this.height);
    ctx.save();
    ctx.translate(this.width / 2 + this.pan.x, this.height / 2 + this.pan.y);
    ctx.scale(this.zoom, this.zoom);
    ctx.translate(-this.width / 2, -this.height / 2);

    const q = this.searchTerm.trim().toLowerCase();
    const activeId = this.selectedId || (this.hoveredNode && this.hoveredNode.id);
    const neighbors = new Set();
    if (activeId) {
      neighbors.add(activeId);
      for (const e of this.edges) {
        if (e.source.id === activeId) neighbors.add(e.target.id);
        if (e.target.id === activeId) neighbors.add(e.source.id);
      }
    }

    for (const e of this.edges) {
      const connectedToActive = !activeId || e.source.id === activeId || e.target.id === activeId;
      ctx.globalAlpha = connectedToActive ? 1 : 0.14;

      let stroke = "rgba(148, 163, 184, 0.34)";
      let lw = 1.1;
      let edgeLabel = "";
      if (e.type === "CONTRADICTS") {
        stroke = "#ef4444";
        lw = 2.3;
        edgeLabel = "CONTRADICTS";
      } else if (e.type === "SUPPORTS") {
        stroke = "#22c55e";
        lw = 2.1;
        edgeLabel = "SUPPORTS";
      } else if (activeId && connectedToActive) {
        stroke = "rgba(125, 211, 252, 0.72)";
        lw = 1.6;
        edgeLabel = e.type;
      }

      this._drawArrow(ctx, e.source.x, e.source.y, e.target.x, e.target.y, e.target.r, stroke, lw, edgeLabel);
    }

    for (const n of this.nodes) {
      const matchesSearch = !q || n.fullTitle.toLowerCase().includes(q) || n.label.toLowerCase().includes(q);
      const matchesLabel = this.labelFilter === "ALL" || n.label === this.labelFilter;
      const matchesNeighbor = !activeId || neighbors.has(n.id);
      const visible = matchesSearch && matchesLabel && matchesNeighbor;

      ctx.globalAlpha = visible ? 1 : 0.17;
      ctx.beginPath();
      ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
      ctx.fillStyle = n.color;
      ctx.shadowColor = visible ? n.color : "transparent";
      ctx.shadowBlur = n.id === this.selectedId ? 14 : 5;
      ctx.fill();
      ctx.shadowBlur = 0;

      if (n.id === this.selectedId || n === this.hoveredNode || (q && matchesSearch)) {
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = "#ffffff";
        ctx.stroke();
      }

      if (visible && (this.zoom > 0.7 || n.label === "Paper" || n.label === "Topic" || n.label === "Method" || activeId)) {
        ctx.font = "11px Inter, sans-serif";
        ctx.fillStyle = "#e2e8f0";
        ctx.fillText(n.shortTitle, n.x + n.r + 5, n.y + 4);
      }
      ctx.globalAlpha = 1;
    }

    ctx.restore();
  }

  _loop() {
    if (this.ticks < 230 || this.dragNode) this._stepPhysics();
    this._draw();
    this.animId = requestAnimationFrame(() => this._loop());
  }
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

async function loadTelemetry() {
  const stats = await fetchJson("/api/stats");
  const kb = (stats.memory_used_bytes / 1024).toFixed(1);
  document.getElementById("telemetry-pill").textContent =
    `${stats.total_nodes} Nodes · ${stats.total_relationships} Edges · ${kb} KB Relate RAM`;

  const n = stats.nodes_by_label || {};
  const r = stats.relationships_by_type || {};
  document.getElementById("kpi-papers").textContent = n.Paper || 0;
  document.getElementById("kpi-claims").textContent = n.Claim || 0;
  document.getElementById("kpi-evidence").textContent = n.Evidence || 0;
  document.getElementById("kpi-contradictions").textContent = r.CONTRADICTS || 0;
  document.getElementById("kpi-methods").textContent = `${n.Method || 0} / ${n.Dataset || 0}`;
  document.getElementById("kpi-ram").textContent = `${kb} KB`;
}

async function loadTopicsAndGraph(topicId = null) {
  const [{ topics }, graph] = await Promise.all([
    fetchJson("/api/topics"),
    fetchJson(topicId ? `/api/graph?topic_id=${encodeURIComponent(topicId)}` : "/api/graph"),
  ]);

  const container = document.getElementById("topic-filters");
  container.innerHTML = "";
  const allBtn = document.createElement("button");
  allBtn.className = `topic-btn ${!topicId ? "active" : ""}`;
  allBtn.innerHTML = `<span>All Topics</span><span>${topics.reduce((a, b) => a + b.claim_count, 0)}</span>`;
  allBtn.onclick = () => loadTopicsAndGraph(null);
  container.appendChild(allBtn);

  for (const t of topics) {
    const btn = document.createElement("button");
    btn.className = `topic-btn ${topicId === t.id ? "active" : ""}`;
    btn.innerHTML = `<span>${esc(t.name)}</span><span>${t.paper_count}p</span>`;
    btn.onclick = () => loadTopicsAndGraph(t.id);
    container.appendChild(btn);
  }

  mainViewer.setData(graph);
}

function renderInspector(node, edges) {
  const label = (node.labels && node.labels[0]) || "Node";
  const props = node.properties || {};
  const connected = edges.filter((e) => e.source.id === node.id || e.target.id === node.id);

  let html = `<span class="insp-badge">${esc(label)}</span>`;
  html += `<h4 style="margin:4px 0 8px;">${esc(props.title || props.name || props.statement || props.id)}</h4>`;

  if (label === "Evidence") {
    html += `<div class="quote-block">"${esc(props.quote)}"</div>`;
    html += `<p class="small muted">Page ${esc(props.page)} · ${esc(props.section)}</p>`;
    if (props.metric_summary) html += `<p><strong>Metric:</strong> ${esc(props.metric_summary)}</p>`;
  } else if (label === "Paper") {
    html += `<p class="small muted">${esc(props.authors)} (${esc(props.year)}) · ${esc(props.venue)}</p>`;
    if (props.doi) html += `<p class="small"><code>DOI: ${esc(props.doi)}</code></p>`;
    html += `<p>${esc(props.abstract)}</p>`;
  } else if (label === "Claim") {
    html += `<p><strong>Polarity:</strong> <code>${esc(props.polarity)}</code> · <strong>Confidence:</strong> ${esc(props.confidence)}</p>`;
  } else {
    for (const [k, v] of Object.entries(props)) {
      if (k !== "id") html += `<p><strong>${esc(k)}:</strong> ${esc(v)}</p>`;
    }
  }

  html += `<div class="insp-card"><strong>Connected Context (${connected.length})</strong>`;
  for (const e of connected.slice(0, 16)) {
    const other = e.source.id === node.id ? e.target : e.source;
    const dir = e.source.id === node.id ? "→" : "←";
    const extra = e.raw?.properties?.reason ? `<div class="small muted" style="margin-top:2px;">${esc(e.raw.properties.reason)}</div>` : "";
    html += `<div style="margin-top:7px;"><code>${esc(e.type)}</code> ${dir} <strong style="color:${other.color}">${esc(other.label)}</strong>: ${esc(other.shortTitle)}${extra}</div>`;
  }
  html += `</div>`;
  document.getElementById("inspector-body").innerHTML = html;
}

async function runAsk(question) {
  const btn = document.getElementById("btn-ask");
  btn.disabled = true;
  btn.textContent = "Querying Relate...";
  try {
    const { provider, model, apiKey } = getByokSettings();
    const res = await fetchJson("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, provider, model: model || null, api_key: apiKey || null }),
    });
    document.getElementById("ask-result").classList.remove("hidden");
    const v = res.verification;
    document.getElementById("ask-verif-bar").innerHTML = `
      <span><strong>Mode:</strong> <code>${esc(res.mode)}</code></span>
      <span><strong>Grounded Claims:</strong> ${v.grounded_claims}</span>
      <span><strong>Evidence Quotes:</strong> ${v.evidence_quotes}</span>
      <span><strong>Contradictions:</strong> ${v.contradictions_detected}</span>
      <span><strong>Relate Query:</strong> ${v.query_elapsed_ms} ms</span>
    `;
    document.getElementById("ask-answer").innerHTML = renderSafeMarkdown(res.answer);

    const citBox = document.getElementById("ask-citations");
    citBox.innerHTML = res.citations
      .map((c) => {
        const ev = (c.evidences || []).find((x) => x && x.quote);
        const quoteHtml = ev
          ? `<div class="quote-block">"${esc(ev.quote)}" <span class="muted small">(Page ${esc(ev.page)}, ${esc(ev.section || "Body")})</span></div>`
          : "";
        return `
          <div class="citation-card">
            <div><strong>${esc(c.paper_title)}</strong> (${esc(c.year)}) · <code>hybrid ${c.hybrid_score}</code></div>
            <div class="small muted">${esc(c.authors)} · Methods: ${esc((c.methods || []).join(", "))} · Datasets: ${esc((c.datasets || []).join(", "))}</div>
            <p style="margin:6px 0;">${esc(c.claim_statement)}</p>
            ${quoteHtml}
          </div>`;
      })
      .join("");

    const alerts = document.getElementById("ask-contradictions");
    alerts.innerHTML = res.contradiction_alerts.length
      ? res.contradiction_alerts
          .map(
            (a) => `<div class="alert-red"><strong>Contradiction Alert:</strong> ${esc(a.source_paper)} vs ${esc(a.target_paper)}<br/><span class="small">${esc(a.reason)}</span></div>`
          )
          .join("")
      : `<div class="muted small">No direct contradictions among retrieved claims.</div>`;

    subViewer.setData(res.subgraph);
  } catch (err) {
    alert("Error: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Query Relate Graph";
  }
}

async function loadGapsAndContradictions() {
  const [cData, gData] = await Promise.all([fetchJson("/api/contradictions"), fetchJson("/api/gaps")]);

  document.getElementById("contradictions-list").innerHTML = cData.contradictions
    .map(
      (c) => `
      <div class="contra-card">
        <div><span class="pill">${esc((c.topics || []).join(", "))}</span></div>
        <div class="contra-vs">
          <div class="contra-side">
            <strong>${esc(c.source_paper_title)} (${esc(c.source_year)})</strong>
            <div class="small muted">${esc((c.source_methods || []).join(", "))} · ${esc((c.source_datasets || []).join(", "))}</div>
            <p>${esc(c.source_claim)}</p>
            ${c.source_quote ? `<div class="quote-block">"${esc(c.source_quote)}" (p. ${esc(c.source_page)})</div>` : ""}
          </div>
          <div class="contra-side">
            <strong>${esc(c.target_paper_title)} (${esc(c.target_year)})</strong>
            <div class="small muted">${esc((c.target_methods || []).join(", "))} · ${esc((c.target_datasets || []).join(", "))}</div>
            <p>${esc(c.target_claim)}</p>
            ${c.target_quote ? `<div class="quote-block">"${esc(c.target_quote)}" (p. ${esc(c.target_page)})</div>` : ""}
          </div>
        </div>
        <div><strong>Why they conflict:</strong> ${esc(c.reason)}</div>
        <div class="small muted" style="margin-top:4px;"><strong>Methodological Diff:</strong> ${esc(c.methodological_diff)}</div>
      </div>`
    )
    .join("");

  // Render Topic x Method Heatmap Matrix
  const cov = gData.coverage_matrix || [];
  const topics = [...new Set(cov.map((x) => x.topic))];
  const methods = [...new Set(cov.map((x) => x.method))];
  const countMap = new Map(cov.map((x) => [`${x.topic}||${x.method}`, x.paper_count]));
  document.getElementById("coverage-matrix").innerHTML = `
    <table>
      <thead><tr><th>Topic \\ Method</th>${methods.map((m) => `<th>${esc(m)}</th>`).join("")}</tr></thead>
      <tbody>
        ${topics
          .map(
            (t) =>
              `<tr><td><strong>${esc(t)}</strong></td>${methods
                .map((m) => {
                  const cnt = countMap.get(`${t}||${m}`) || 0;
                  return `<td>${cnt > 0 ? `<span class="cell-hit">${cnt}</span>` : `<span class="cell-gap">GAP</span>`}</td>`;
                })
                .join("")}</tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  const gaps = gData.untested_method_topic_pairs || [];
  document.getElementById("untested-gaps-table").innerHTML = `
    <table>
      <thead><tr><th>Topic</th><th>Missing Method</th><th>Category</th><th>Topic Claims</th></tr></thead>
      <tbody>
        ${gaps
          .map(
            (g) => `<tr><td>${esc(g.topic)}</td><td><strong>${esc(g.method)}</strong></td><td>${esc(g.method_category)}</td><td>${g.topic_claims}</td></tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  const fragile = gData.fragile_claims || [];
  document.getElementById("fragile-claims-list").innerHTML = fragile
    .slice(0, 8)
    .map(
      (f) => `
      <div class="paper-item" style="cursor:default;">
        <div><strong>${esc(f.paper_title)} (${esc(f.year)})</strong> · ${f.contradiction_count > 0 ? `<span class="pill" style="color:#fca5a5;">Contradicted (${f.contradiction_count})</span>` : `<span class="pill">Unreplicated</span>`}</div>
        <div style="margin-top:4px;">${esc(f.statement)}</div>
        <div class="small muted">Dataset: ${esc((f.datasets || []).join(", "))} · Method: ${esc((f.methods || []).join(", "))}</div>
      </div>`
    )
    .join("");
}

async function openPaperModal(paperId) {
  const detail = await fetchJson(`/api/papers/${encodeURIComponent(paperId)}`);
  const p = detail.paper;
  document.getElementById("paper-modal-title").textContent = `${p.title} (${p.year})`;
  document.getElementById("paper-modal-body").innerHTML = `
    <p class="small muted">${esc(p.authors)} · ${esc(p.venue)} ${p.doi ? `· DOI: ${esc(p.doi)}` : ""}</p>
    <p>${esc(p.abstract)}</p>
    <div>
      ${(detail.methods || []).map((m) => `<span class="pill">Method: ${esc(m.name)}</span>`).join("")}
      ${(detail.datasets || []).map((d) => `<span class="pill">Dataset: ${esc(d.name)} (${esc(d.period)})</span>`).join("")}
      ${(detail.topics || []).map((t) => `<span class="pill">Topic: ${esc(t.name)}</span>`).join("")}
    </div>
    <h4 style="margin:12px 0 6px;">Extracted Claims &amp; Verbatim Evidence</h4>
    ${(detail.claims || []).map((c) => `<div class="insp-card"><strong>${esc(c.statement)}</strong><div class="small muted">Polarity: ${esc(c.polarity)} · Confidence: ${esc(c.confidence)}</div></div>`).join("")}
    ${(detail.evidences || []).map((e) => `<div class="quote-block">"${esc(e.quote)}" <span class="small muted">(Page ${esc(e.page)}, ${esc(e.section)})</span></div>`).join("")}
  `;
  document.getElementById("paper-modal").classList.remove("hidden");
}

async function loadPapers() {
  const { papers } = await fetchJson("/api/papers");
  document.getElementById("paper-count").textContent = papers.length;
  const list = document.getElementById("papers-list");
  list.innerHTML = papers
    .map(
      (p) => `
      <div class="paper-item" data-paper-id="${esc(p.id)}">
        <div><strong>${esc(p.title)}</strong> (${esc(p.year)})</div>
        <div class="small muted">${esc(p.authors)} · ${esc(p.venue)}</div>
        <p class="small" style="margin:6px 0;">${esc(p.abstract)}</p>
        <div>
          ${(p.methods || []).map((m) => `<span class="pill">Method: ${esc(m)}</span>`).join("")}
          ${(p.datasets || []).map((d) => `<span class="pill">Dataset: ${esc(d)}</span>`).join("")}
          ${(p.topics || []).map((t) => `<span class="pill">Topic: ${esc(t)}</span>`).join("")}
        </div>
      </div>`
    )
    .join("");
  list.querySelectorAll(".paper-item").forEach((card) => {
    card.onclick = () => openPaperModal(card.dataset.paperId);
  });
}

async function loadCypherPresets() {
  const { presets } = await fetchJson("/api/cypher/presets");
  const el = document.getElementById("cypher-presets");
  el.innerHTML = "";
  for (const p of presets) {
    const btn = document.createElement("button");
    btn.className = "chip";
    btn.textContent = p.name;
    btn.title = p.description;
    btn.onclick = () => {
      document.getElementById("cypher-input").value = p.cypher;
    };
    el.appendChild(btn);
  }
}

async function runCypher() {
  const cypher = document.getElementById("cypher-input").value;
  const read_only = document.getElementById("cypher-readonly").checked;
  const errEl = document.getElementById("cypher-error");
  errEl.classList.add("hidden");
  try {
    const res = await fetchJson("/api/cypher", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cypher, read_only }),
    });
    const s = res.summary;
    document.getElementById("cypher-timing").textContent =
      `type=${s.query_type} · total=${s.elapsed_ms}ms (parse=${s.parse_ms}ms, plan=${s.plan_ms}ms, exec=${s.execute_ms}ms) · ${res.rows.length} rows`;

    if (!res.rows.length) {
      document.getElementById("cypher-results").innerHTML = `<p class="muted">Query returned 0 rows.</p>`;
      return;
    }
    const cols = res.columns;
    document.getElementById("cypher-results").innerHTML = `
      <table>
        <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
        <tbody>
          ${res.rows
            .map(
              (r) =>
                `<tr>${cols
                  .map((c) => {
                    const val = r[c];
                    const str = typeof val === "object" && val !== null ? JSON.stringify(val) : String(val ?? "");
                    return `<td>${esc(str)}</td>`;
                  })
                  .join("")}</tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  mainViewer = new ForceGraphCanvas(
    document.getElementById("graph-canvas"),
    renderInspector,
    document.getElementById("graph-tooltip")
  );
  subViewer = new ForceGraphCanvas(document.getElementById("subgraph-canvas"));

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "explorer") mainViewer.resize();
      if (btn.dataset.tab === "ask") subViewer.resize();
    });
  });

  document.getElementById("graph-search").addEventListener("input", (e) => {
    mainViewer.searchTerm = e.target.value;
  });
  document.querySelectorAll(".label-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".label-chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      mainViewer.labelFilter = chip.dataset.label;
    });
  });
  document.getElementById("btn-zoom-in").addEventListener("click", () => {
    mainViewer.zoom = Math.min(2.8, mainViewer.zoom * 1.18);
  });
  document.getElementById("btn-zoom-out").addEventListener("click", () => {
    mainViewer.zoom = Math.max(0.35, mainViewer.zoom * 0.85);
  });
  document.getElementById("btn-fit-graph").addEventListener("click", () => mainViewer.fitToView());
  document.getElementById("btn-reset-zoom").addEventListener("click", () => mainViewer.resetView());

  document.querySelectorAll(".sample-q").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("ask-input").value = btn.dataset.q;
      runAsk(btn.dataset.q);
    });
  });
  document.getElementById("btn-ask").addEventListener("click", () => {
    const q = document.getElementById("ask-input").value.trim();
    if (q) runAsk(q);
  });

  document.getElementById("btn-refresh-gaps").addEventListener("click", loadGapsAndContradictions);
  document.getElementById("btn-run-cypher").addEventListener("click", runCypher);

  document.getElementById("ingest-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn-ingest");
    const status = document.getElementById("ingest-status");
    btn.disabled = true;
    btn.textContent = "Ingesting into Relate...";
    try {
      const fd = new FormData();
      const fileInput = document.getElementById("ingest-file");
      if (fileInput.files[0]) fd.append("file", fileInput.files[0]);
      const rawText = document.getElementById("ingest-text").value.trim();
      if (rawText) fd.append("raw_text", rawText);
      const title = document.getElementById("ingest-title").value.trim();
      if (title) fd.append("title", title);
      const authors = document.getElementById("ingest-authors").value.trim();
      if (authors) fd.append("authors", authors);
      const year = document.getElementById("ingest-year").value.trim();
      if (year) fd.append("year", year);

      const { provider, model, apiKey } = getByokSettings();
      if (apiKey) {
        fd.append("api_key", apiKey);
        fd.append("provider", provider);
        if (model) fd.append("model", model);
      }

      const res = await fetchJson("/api/ingest", { method: "POST", body: fd });
      status.classList.remove("hidden");
      status.innerHTML = `
        <strong>Ingested into Relate (${esc(res.extraction_mode)}):</strong> ${esc(res.paper.title)}<br/>
        Claims added: ${res.paper.claims_added} · Auto-linked relations: ${res.auto_linked_relations.length}
      `;
      await Promise.all([loadTelemetry(), loadTopicsAndGraph(null), loadPapers(), loadGapsAndContradictions()]);
    } catch (err) {
      alert("Ingestion failed: " + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Extract & Commit to Relate";
    }
  });

  document.getElementById("btn-close-paper").onclick = () =>
    document.getElementById("paper-modal").classList.add("hidden");

  const modal = document.getElementById("byok-modal");
  document.getElementById("btn-byok").onclick = () => {
    const s = getByokSettings();
    document.getElementById("byok-provider").value = s.provider;
    document.getElementById("byok-model").value = s.model;
    document.getElementById("byok-key").value = s.apiKey;
    modal.classList.remove("hidden");
  };
  document.getElementById("btn-close-byok").onclick = () => modal.classList.add("hidden");
  document.getElementById("btn-save-byok").onclick = () => {
    sessionStorage.setItem("vg_provider", document.getElementById("byok-provider").value);
    sessionStorage.setItem("vg_model", document.getElementById("byok-model").value.trim());
    sessionStorage.setItem("vg_api_key", document.getElementById("byok-key").value.trim());
    updateByokBadge();
    modal.classList.add("hidden");
  };
  document.getElementById("btn-clear-byok").onclick = () => {
    sessionStorage.removeItem("vg_api_key");
    sessionStorage.removeItem("vg_model");
    updateByokBadge();
    modal.classList.add("hidden");
  };

  updateByokBadge();
  await Promise.all([
    loadTelemetry(),
    loadTopicsAndGraph(null),
    loadGapsAndContradictions(),
    loadPapers(),
    loadCypherPresets(),
  ]);
});
