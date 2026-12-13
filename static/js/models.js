async function loadAvailableModels() {
  const selects = [modelSelect, evalModelSelect].filter(Boolean);
  if (selects.length === 0) return;

  try {
    const resp = await fetch("/api/models");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const models = data.models || [];
    const defaultModel = data.default_model || "";

    if (models.length === 0) {
      const label = data.gemini_configured
        ? "Tidak ada model aktif"
        : "API Key belum diset";
      selects.forEach((sel) => {
        sel.innerHTML = `<option value="">${label}</option>`;
      });
      return;
    }

    selects.forEach((sel) => {
      sel.innerHTML = "";
      models.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.name;
        if (m.id === defaultModel) opt.selected = true;
        sel.appendChild(opt);
      });
    });
  } catch (err) {
    console.warn("Gagal memuat daftar model:", err);
    selects.forEach((sel) => {
      sel.innerHTML = `<option value="">Gagal memuat model</option>`;
    });
  }
}

loadAvailableModels();
