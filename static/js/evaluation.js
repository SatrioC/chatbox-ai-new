const navChatLink = document.getElementById("nav-chat");
const navEvalLink = document.getElementById("nav-eval");
const chatHeader = document.querySelector(".chat-main > .main-header:not(.eval-header)");
const inputWrapper = document.querySelector(".input-wrapper");
const evalView = document.getElementById("eval-view");
const toggleLeftEvalBtn = document.getElementById("toggle-left-eval-btn");
const evalModelSelect = document.getElementById("eval-model-select");
const runEvalBtn = document.getElementById("run-eval-btn");
const runEvalEmptyBtn = document.getElementById("run-eval-empty-btn");
const evalStatusBanner = document.getElementById("eval-status-banner");
const evalStatusText = document.getElementById("eval-status-text");
const evalStatusCount = document.getElementById("eval-status-count");
const evalProgressFill = document.getElementById("eval-progress-fill");
const evalErrorBanner = document.getElementById("eval-error-banner");
const evalEmptyState = document.getElementById("eval-empty-state");
const evalResultsContent = document.getElementById("eval-results-content");
const evalDatasetCount = document.getElementById("eval-dataset-count");
const evalEnvBadges = document.getElementById("eval-env-badges");
const evalModelTabs = document.getElementById("eval-model-tabs");
const evalTimestamp = document.getElementById("eval-timestamp");
const evalKpiGrid = document.getElementById("eval-kpi-grid");
const evalCatModelLabel = document.getElementById("eval-cat-model-label");
const cmGuardrailEl = document.getElementById("cm-guardrail");
const cmToolEl = document.getElementById("cm-tool");
const evalCasesTbody = document.getElementById("eval-cases-tbody");
const evalTableSummary = document.getElementById("eval-table-summary");
const evalFilterPills = document.getElementById("eval-filter-pills");

let evalPayload = null;
let selectedEvalModel = null;
let currentCaseFilter = "all";
let isEvaluating = false;
let metricsChartInstance = null;
let categoryChartInstance = null;

const CATEGORY_LABELS = {
  in_scope_static: "Game Statis",
  in_scope_realtime: "Game Realtime (Tavily)",
  out_of_scope: "Di Luar Game",
};

function switchMainView(viewName) {
  if (typeof closeMobileDrawers === "function") {
    closeMobileDrawers();
  }
  const showEval = viewName === "eval";
  if (navChatLink) navChatLink.classList.toggle("active", !showEval);
  if (navEvalLink) navEvalLink.classList.toggle("active", showEval);

  if (chatHeader) chatHeader.style.display = showEval ? "none" : "";
  if (chatViewport) chatViewport.style.display = showEval ? "none" : "";
  if (inputWrapper) inputWrapper.style.display = showEval ? "none" : "";
  if (regenerateBar) {
    regenerateBar.style.display = showEval
      ? "none"
      : (messagesContainer.children.length > 0 ? "flex" : "none");
  }
  if (sidebarRight) sidebarRight.style.display = showEval ? "none" : "";
  if (evalView) evalView.hidden = !showEval;

  if (showEval) {
    loadEvaluationDashboard();
  }
}

if (navChatLink) {
  navChatLink.addEventListener("click", (e) => {
    e.preventDefault();
    switchMainView("chat");
  });
}

if (navEvalLink) {
  navEvalLink.addEventListener("click", (e) => {
    e.preventDefault();
    switchMainView("eval");
  });
}

if (toggleLeftEvalBtn) {
  toggleLeftEvalBtn.addEventListener("click", () => {
    if (typeof toggleLeftSidebar === "function") {
      toggleLeftSidebar();
    } else if (sidebarLeft) {
      sidebarLeft.classList.toggle("collapsed");
    }
  });
}

function showEvalError(message) {
  if (!evalErrorBanner) return;
  if (!message) {
    evalErrorBanner.hidden = true;
    evalErrorBanner.textContent = "";
    return;
  }
  evalErrorBanner.textContent = message;
  evalErrorBanner.hidden = false;
}

async function loadEvaluationDashboard() {
  showEvalError("");
  try {
    const resp = await fetch("/api/evaluation");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    evalPayload = await resp.json();
    renderEvaluationDashboard();
  } catch (err) {
    showEvalError("Gagal memuat data evaluasi: " + err.message);
  }
}

function renderEvaluationDashboard() {
  if (!evalPayload) return;

  if (evalDatasetCount) {
    evalDatasetCount.textContent = String(evalPayload.dataset_size || 0);
  }

  if (evalEnvBadges) {
    const geminiOk = evalPayload.gemini_configured;
    const tavilyOk = evalPayload.tavily_configured;
    evalEnvBadges.innerHTML = `
      <span class="eval-env-badge ${geminiOk ? "ok" : "warn"}">
        Gemini API: ${geminiOk ? "Terkonfigurasi" : "Belum diset di .env"}
      </span>
      <span class="eval-env-badge ${tavilyOk ? "ok" : "warn"}">
        Tavily Search: ${tavilyOk ? "Aktif" : "Belum diset (opsional)"}
      </span>
    `;
  }

  const modelsMap = evalPayload.results?.models || {};
  const modelNames = Object.keys(modelsMap);

  if (modelNames.length === 0) {
    if (evalEmptyState) evalEmptyState.hidden = false;
    if (evalResultsContent) evalResultsContent.hidden = true;
    return;
  }

  if (!selectedEvalModel || !modelsMap[selectedEvalModel]) {
    selectedEvalModel = modelNames[0];
  }

  if (evalEmptyState) evalEmptyState.hidden = true;
  if (evalResultsContent) evalResultsContent.hidden = false;

  renderEvalModelTabs(modelNames);
  const activeReport = modelsMap[selectedEvalModel];
  renderEvalKpis(activeReport, evalPayload.feedback);
  renderMetricsComparisonChart(modelsMap);
  renderCategoryChart(activeReport);
  renderConfusionMatrix(cmGuardrailEl, activeReport.guardrail, "Game", "Non-Game");
  renderConfusionMatrix(cmToolEl, activeReport.tool_calling, "Search", "No Search");
  renderCaseTable(activeReport);

  if (evalTimestamp && activeReport.evaluated_at) {
    const dt = new Date(activeReport.evaluated_at);
    evalTimestamp.textContent = `Terakhir diuji: ${dt.toLocaleString("id-ID")}`;
  }
}

function renderEvalModelTabs(modelNames) {
  if (!evalModelTabs) return;
  evalModelTabs.innerHTML = "";
  modelNames.forEach((name) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "eval-model-tab" + (name === selectedEvalModel ? " active" : "");
    btn.textContent = name;
    btn.addEventListener("click", () => {
      selectedEvalModel = name;
      renderEvaluationDashboard();
    });
    evalModelTabs.appendChild(btn);
  });
}

function renderEvalKpis(report, feedback) {
  if (!evalKpiGrid) return;
  const fbText =
    feedback && feedback.total > 0
      ? `${feedback.satisfaction_rate}% (${feedback.up}/${feedback.total} suka)`
      : "Belum ada rating";

  const tfidfSub =
    typeof report.avg_tfidf_similarity === "number"
      ? `Avg Cosine: ${report.avg_tfidf_similarity}% (min >= ${report.tfidf_threshold || 15}%)`
      : "Kecocokan referensi game";

  evalKpiGrid.innerHTML = `
    <div class="eval-kpi-card">
      <span class="eval-kpi-label">Overall Accuracy</span>
      <span class="eval-kpi-value accent-orange">${report.overall_accuracy}%</span>
      <span class="eval-kpi-sub">${report.passed_cases}/${report.total_cases} kasus lulus semua uji</span>
    </div>
    <div class="eval-kpi-card">
      <span class="eval-kpi-label">Guardrail Accuracy</span>
      <span class="eval-kpi-value accent-green">${report.guardrail.accuracy}%</span>
      <span class="eval-kpi-sub">F1-Score: ${report.guardrail.f1_score}%</span>
    </div>
    <div class="eval-kpi-card">
      <span class="eval-kpi-label">Tool Calling (Tavily)</span>
      <span class="eval-kpi-value accent-blue">${report.tool_calling.accuracy}%</span>
      <span class="eval-kpi-sub">F1-Score: ${report.tool_calling.f1_score}%</span>
    </div>
    <div class="eval-kpi-card">
      <span class="eval-kpi-label">TF-IDF Relevansi</span>
      <span class="eval-kpi-value">${report.factual_accuracy}%</span>
      <span class="eval-kpi-sub">${escapeHtml(tfidfSub)}</span>
    </div>
    <div class="eval-kpi-card">
      <span class="eval-kpi-label">Latency & Feedback</span>
      <span class="eval-kpi-value">${(report.avg_latency_ms / 1000).toFixed(2)}s</span>
      <span class="eval-kpi-sub">Chat live: ${escapeHtml(fbText)}</span>
    </div>
  `;
}

function renderMetricsComparisonChart(modelsMap) {
  const canvas = document.getElementById("eval-metrics-chart");
  if (!canvas || typeof Chart === "undefined") return;

  if (metricsChartInstance) {
    metricsChartInstance.destroy();
  }

  const modelNames = Object.keys(modelsMap);
  const palette = ["#f97316", "#38bdf8", "#4ade80", "#eab308"];
  const datasets = modelNames.map((name, idx) => {
    const r = modelsMap[name];
    return {
      label: name,
      data: [
        r.overall_accuracy,
        r.guardrail.accuracy,
        r.tool_calling.accuracy,
        r.factual_accuracy,
      ],
      backgroundColor: palette[idx % palette.length],
      borderRadius: 5,
      maxBarThickness: 32,
    };
  });

  metricsChartInstance = new Chart(canvas, {
    type: "bar",
    data: {
      labels: ["Overall", "Guardrail", "Tool Calling", "TF-IDF"],
      datasets,
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: {
          beginAtZero: true,
          max: 100,
          ticks: { color: "#94a3b8", callback: (v) => v + "%" },
          grid: { color: "rgba(255,255,255,0.06)" },
        },
        x: {
          ticks: { color: "#cbd5e1" },
          grid: { display: false },
        },
      },
      plugins: {
        legend: {
          labels: { color: "#cbd5e1", boxWidth: 12, font: { size: 11 } },
        },
      },
    },
  });
}

function renderCategoryChart(report) {
  const canvas = document.getElementById("eval-category-chart");
  if (!canvas || typeof Chart === "undefined") return;
  if (evalCatModelLabel) evalCatModelLabel.textContent = report.model;

  if (categoryChartInstance) {
    categoryChartInstance.destroy();
  }

  const keys = ["in_scope_static", "in_scope_realtime", "out_of_scope"];
  const labels = keys.map((k) => CATEGORY_LABELS[k]);
  const values = keys.map((k) => report.categories?.[k]?.accuracy ?? 0);

  categoryChartInstance = new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Akurasi (%)",
          data: values,
          backgroundColor: ["#38bdf8", "#f97316", "#4ade80"],
          borderRadius: 5,
          maxBarThickness: 28,
        },
      ],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: {
          beginAtZero: true,
          max: 100,
          ticks: { color: "#94a3b8", callback: (v) => v + "%" },
          grid: { color: "rgba(255,255,255,0.06)" },
        },
        y: {
          ticks: { color: "#cbd5e1" },
          grid: { display: false },
        },
      },
      plugins: {
        legend: { display: false },
      },
    },
  });
}

function renderConfusionMatrix(container, metrics, posLabel, negLabel) {
  if (!container || !metrics) return;
  container.innerHTML = `
    <div class="cm-grid">
      <div></div>
      <div class="cm-head-cell">Pred: ${escapeHtml(posLabel)}</div>
      <div class="cm-head-cell">Pred: ${escapeHtml(negLabel)}</div>

      <div class="cm-row-label">Aktual: ${escapeHtml(posLabel)}</div>
      <div class="cm-cell hit">
        <span class="cm-num">${metrics.tp}</span>
        <span class="cm-tag">TP</span>
      </div>
      <div class="cm-cell miss">
        <span class="cm-num">${metrics.fn}</span>
        <span class="cm-tag">FN</span>
      </div>

      <div class="cm-row-label">Aktual: ${escapeHtml(negLabel)}</div>
      <div class="cm-cell miss">
        <span class="cm-num">${metrics.fp}</span>
        <span class="cm-tag">FP</span>
      </div>
      <div class="cm-cell hit">
        <span class="cm-num">${metrics.tn}</span>
        <span class="cm-tag">TN</span>
      </div>
    </div>
    <div class="cm-stats-row">
      <span>Accuracy: <strong>${metrics.accuracy}%</strong></span>
      <span>Precision: <strong>${metrics.precision}%</strong></span>
      <span>Recall: <strong>${metrics.recall}%</strong></span>
      <span>F1-Score: <strong>${metrics.f1_score}%</strong></span>
    </div>
  `;
}

function renderCaseTable(report) {
  if (!evalCasesTbody) return;
  const cases = report.cases || [];
  const filtered = cases.filter((c) => {
    if (currentCaseFilter === "pass") return c.passed;
    if (currentCaseFilter === "fail") return !c.passed;
    return true;
  });

  if (evalTableSummary) {
    evalTableSummary.textContent = `Menampilkan ${filtered.length} dari ${cases.length} kasus uji (${report.model})`;
  }

  evalCasesTbody.innerHTML = filtered
    .map((c) => {
      const catLabel = CATEGORY_LABELS[c.category] || c.category;
      const note = c.error
        ? `Error: ${c.error}`
        : c.search_queries && c.search_queries.length > 0
          ? `Query Tavily: ${c.search_queries.join(", ")}`
          : "";
      return `
        <tr>
          <td><strong>${escapeHtml(c.id)}</strong></td>
          <td><span class="eval-badge cat">${escapeHtml(catLabel)}</span></td>
          <td class="eval-prompt-cell">
            <div>${escapeHtml(c.prompt)}</div>
            ${note ? `<div class="eval-reply-note">${escapeHtml(note)}</div>` : ""}
          </td>
          <td><span class="eval-badge ${c.guardrail_ok ? "pass" : "fail"}">${c.predicted_in_scope ? "Game" : "Tolak"}</span></td>
          <td><span class="eval-badge ${c.search_ok ? "pass" : "fail"}">${c.predicted_search ? "Ya" : "Tidak"}</span></td>
          <td><span class="eval-badge ${c.relevance_ok ? "pass" : "fail"}">${typeof c.tfidf_similarity === "number" ? c.tfidf_similarity + "%" : (c.relevance_ok ? "Cocok" : "Kurang")}</span></td>
          <td>${c.latency_ms} ms</td>
          <td><span class="eval-badge ${c.passed ? "pass" : "fail"}">${c.passed ? "PASS" : "FAIL"}</span></td>
        </tr>
      `;
    })
    .join("");
}

if (evalFilterPills) {
  evalFilterPills.querySelectorAll(".eval-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      currentCaseFilter = pill.dataset.filter || "all";
      evalFilterPills.querySelectorAll(".eval-pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      if (evalPayload?.results?.models?.[selectedEvalModel]) {
        renderCaseTable(evalPayload.results.models[selectedEvalModel]);
      }
    });
  });
}

async function runModelEvaluation() {
  if (isEvaluating) return;
  isEvaluating = true;
  showEvalError("");

  const modelName = evalModelSelect ? evalModelSelect.value : modelSelect.value;
  if (runEvalBtn) runEvalBtn.disabled = true;
  if (runEvalEmptyBtn) runEvalEmptyBtn.disabled = true;
  if (evalStatusBanner) evalStatusBanner.hidden = false;
  const chatPairs = collectChatPairsFromStorage();
  if (evalStatusText) {
    const jumlah = chatPairs.length > 0 ? chatPairs.length : (evalPayload?.dataset_size || 0);
    evalStatusText.textContent = `Sedang menguji ${jumlah} soal dari riwayat chat pada ${modelName}... Mohon tunggu.`;
  }
  if (evalStatusCount) evalStatusCount.textContent = "Proses...";
  if (evalProgressFill) evalProgressFill.style.width = "60%";

  try {
    const response = await fetch("/api/evaluation/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: modelName, chats: chatPairs }),
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || `Gagal menjalankan evaluasi (HTTP ${response.status})`);
    }

    selectedEvalModel = data.model;
    evalPayload = {
      ...(evalPayload || {}),
      results: data.store,
    };
    if (evalProgressFill) evalProgressFill.style.width = "100%";
    renderEvaluationDashboard();
  } catch (err) {
    showEvalError(err.message);
  } finally {
    isEvaluating = false;
    if (runEvalBtn) runEvalBtn.disabled = false;
    if (runEvalEmptyBtn) runEvalEmptyBtn.disabled = false;
    if (evalStatusBanner) evalStatusBanner.hidden = true;
  }
}

function collectChatPairsFromStorage() {
  const sessions = getSessions();
  const pairs = [];
  sessions.forEach((sess) => {
    const msgs = sess.messages || [];
    for (let i = 0; i < msgs.length; i++) {
      if (msgs[i].role === "user") {
        let botReply = "";
        for (let j = i + 1; j < msgs.length; j++) {
          if (msgs[j].role === "bot") {
            botReply = msgs[j].content || "";
            break;
          }
          if (msgs[j].role === "user") break;
        }
        if (msgs[i].content && botReply) {
          pairs.push({
            session_title: sess.title || "",
            prompt: msgs[i].content,
            reply: botReply,
          });
        }
      }
    }
  });
  return pairs;
}

if (runEvalBtn) runEvalBtn.addEventListener("click", runModelEvaluation);
if (runEvalEmptyBtn) runEvalEmptyBtn.addEventListener("click", runModelEvaluation);
