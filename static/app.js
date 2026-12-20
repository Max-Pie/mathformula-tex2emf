(() => {
  "use strict";

  const STORAGE_KEY = "mathformula.settings.v1";
  const HISTORY_KEY = "mathformula.history.v1";
  const MIN_SIZE = 6;
  const MAX_SIZE = 200;
  const PLACEHOLDER_TEXT = "输入 TeX 后，点击“生成公式”";

  const EXAMPLES = {
    gauss: String.raw`\int_{-\infty}^{\infty} e^{-x^2}\,\mathrm{d}x = \sqrt{\pi}`,
    euler: String.raw`e^{i\pi} + 1 = 0`,
    schrodinger: String.raw`i\hbar\frac{\partial}{\partial t}\Psi(\mathbf{r},t) = \left[-\frac{\hbar^2}{2m}\nabla^2 + V(\mathbf{r},t)\right]\Psi(\mathbf{r},t)`,
    matrix: String.raw`\begin{pmatrix} a & b \\ c & d \end{pmatrix}\begin{pmatrix} x \\ y \end{pmatrix} = \begin{pmatrix} ax+by \\ cx+dy \end{pmatrix}`,
  };

  const els = {};
  const state = {
    result: null,
    rendering: false,
    copying: false,
    revision: 0,
    history: [],
  };
  let toastTimer = 0;

  const $ = (selector) => document.querySelector(selector);
  const byId = (id) => document.getElementById(id);

  function boot() {
    els.tex = byId("tex");
    els.size = byId("size");
    els.sizeDown = byId("size-down");
    els.sizeUp = byId("size-up");
    els.color = byId("color");
    els.colorLabel = byId("color-label");
    els.preamble = byId("preamble");
    els.autoCopy = byId("auto-copy");
    els.render = byId("render");
    els.renderLabel = byId("render-label");
    els.copyEmf = byId("copy-emf");
    els.copyWord = byId("copy-word");
    els.downloadEmf = byId("download-emf");
    els.dimensions = byId("dimensions");
    els.stage = byId("stage");
    els.preview = byId("preview");
    els.placeholder = byId("placeholder");
    els.placeholderText = byId("placeholder-text");
    els.resultActions = byId("result-actions");
    els.resultNote = byId("result-note");
    els.resultInfo = byId("result-info");
    els.error = byId("error");
    els.errorTitle = byId("error-title");
    els.errorMessage = byId("error-message");
    els.errorLogWrap = byId("error-log-wrap");
    els.errorLog = byId("error-log");
    els.errorClose = byId("error-close");
    els.toast = byId("toast");
    els.texCount = byId("tex-count");
    els.recentWrap = byId("recent-wrap");
    els.recentList = byId("recent-list");
    els.clearHistory = byId("clear-history");
    els.engineStatus = byId("engine-status");
    els.engineLabel = byId("engine-label");

    state.history = loadHistory();
    restoreSettings();
    setDisplay(currentDisplay());
    bindEvents();
    renderHistory();
    updateCount();
    updateColorLabel();
    updateSizePreset();
    updateStageTheme();
    if (els.tex.value.trim()) {
      els.placeholderText.textContent = "已恢复上次的公式，点击“生成公式”";
    }
    fetchStatus();
  }

  // ---- persistence ------------------------------------------------------
  function readJson(key, fallback) {
    try {
      const raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (error) {
      return fallback;
    }
  }

  function writeJson(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      // Private windows and quota errors should not break the editor.
    }
  }

  function saveSettings() {
    writeJson(STORAGE_KEY, {
      tex: els.tex.value,
      size: els.size.value,
      display: currentDisplay(),
      color: els.color.value,
      preamble: els.preamble.value,
      autoCopy: els.autoCopy.checked,
    });
  }

  function restoreSettings() {
    const saved = readJson(STORAGE_KEY, null);
    if (!saved || typeof saved !== "object") {
      return;
    }
    if (typeof saved.tex === "string") {
      els.tex.value = saved.tex;
    }
    if (saved.size !== null && saved.size !== undefined && isValidSize(Number(saved.size))) {
      els.size.value = String(saved.size);
    }
    if (typeof saved.display === "boolean") {
      setDisplay(saved.display);
    }
    if (typeof saved.color === "string" && /^#[0-9a-f]{6}$/i.test(saved.color)) {
      els.color.value = saved.color;
    }
    if (typeof saved.preamble === "string") {
      els.preamble.value = saved.preamble;
    }
    if (typeof saved.autoCopy === "boolean") {
      els.autoCopy.checked = saved.autoCopy;
    }
  }

  // ---- small UI state helpers ------------------------------------------
  function isValidSize(value) {
    return Number.isFinite(value) && value >= MIN_SIZE && value <= MAX_SIZE;
  }

  function currentDisplay() {
    const active = document.querySelector(".segment.is-active");
    return active ? active.dataset.display === "true" : true;
  }

  function setDisplay(display) {
    document.querySelectorAll(".segment").forEach((button) => {
      const isActive = (button.dataset.display === "true") === Boolean(display);
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-pressed", String(isActive));
    });
  }

  function updateSizePreset() {
    const value = Number(els.size.value);
    document.querySelectorAll(".preset").forEach((button) => {
      button.classList.toggle("is-active", Number(button.dataset.size) === value);
    });
  }

  function updateColorLabel() {
    els.colorLabel.textContent = els.color.value.toUpperCase();
  }

  function updateCount() {
    els.texCount.textContent = `${els.tex.value.length} 字符`;
  }

  function updateStageTheme() {
    els.stage.classList.toggle("is-dark", isLightColor(els.color.value));
  }

  function isLightColor(hex) {
    const value = String(hex || "").replace("#", "");
    if (!/^[0-9a-f]{6}$/i.test(value)) {
      return false;
    }
    const r = parseInt(value.slice(0, 2), 16);
    const g = parseInt(value.slice(2, 4), 16);
    const b = parseInt(value.slice(4, 6), 16);
    const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    return luminance > 0.55;
  }

  function touchOutput() {
    state.revision += 1;
    hideError();
    if (state.result) {
      state.result = null;
      els.resultActions.hidden = true;
      els.resultNote.hidden = true;
      els.dimensions.textContent = "参数已修改";
      els.stage.classList.add("is-stale");
      els.stage.classList.remove("is-loading");
      els.copyEmf.disabled = true;
      els.copyWord.disabled = true;
    } else if (els.preview.hidden) {
      els.placeholderText.textContent = els.tex.value.trim()
        ? "点击“生成公式”"
        : PLACEHOLDER_TEXT;
    }
    saveSettings();
  }

  // ---- server status and rendering -------------------------------------
  async function fetchStatus() {
    try {
      const response = await fetch("/api/status", { cache: "no-store" });
      const data = await safeJson(response);
      if (!response.ok) {
        throw new Error(data.error || `HTTP ${response.status}`);
      }
      els.engineStatus.classList.remove("is-error");
      if (data.ready) {
        els.engineStatus.classList.add("is-ready");
        els.engineLabel.textContent = "LaTeX 已就绪";
        els.engineStatus.title = `${data.latex}\n${data.dvisvgm}`;
        els.engineStatus.setAttribute("aria-label", "LaTeX 已就绪");
      } else {
        els.engineStatus.classList.remove("is-ready");
        els.engineStatus.classList.add("is-error");
        els.engineLabel.textContent = "LaTeX 未就绪";
        els.engineStatus.title = data.error || "找不到 LaTeX 渲染环境。";
        els.engineStatus.setAttribute("aria-label", "LaTeX 未就绪");
      }
    } catch (error) {
      els.engineStatus.classList.remove("is-ready");
      els.engineStatus.classList.add("is-error");
      els.engineLabel.textContent = "本机服务未连接";
      els.engineStatus.title = error.message;
      els.engineStatus.setAttribute("aria-label", "本机服务未连接");
    }
  }

  async function safeJson(response) {
    try {
      return await response.json();
    } catch (error) {
      return { error: `服务器返回了无效响应（HTTP ${response.status}）。` };
    }
  }

  function readSizeInput() {
    const value = Number(els.size.value);
    return isValidSize(value) ? value : null;
  }

  function setBusy(busy) {
    state.rendering = busy;
    els.render.disabled = busy;
    els.render.classList.toggle("is-busy", busy);
    els.renderLabel.textContent = busy ? "排版中…" : "生成公式";
    els.stage.classList.toggle("is-loading", busy);
    updateCopyButtons();
  }

  function updateCopyButtons() {
    const disabled = Boolean(state.rendering || state.copying || !state.result);
    els.copyEmf.disabled = disabled;
    els.copyWord.disabled = disabled;
  }

  function showError(message, log = "") {
    els.error.hidden = false;
    els.errorTitle.textContent = "渲染失败";
    els.errorMessage.textContent = message;
    if (log) {
      els.errorLog.textContent = log;
      els.errorLogWrap.hidden = false;
      els.errorLogWrap.open = false;
    } else {
      els.errorLog.textContent = "";
      els.errorLogWrap.hidden = true;
    }
  }

  function hideError() {
    els.error.hidden = true;
  }

  function applyFailurePreview() {
    state.result = null;
    els.preview.hidden = true;
    els.preview.removeAttribute("src");
    els.placeholder.hidden = false;
    els.placeholderText.textContent = "渲染失败，请检查公式";
    els.resultActions.hidden = true;
    els.resultNote.hidden = true;
    els.stage.classList.remove("is-stale");
    els.stage.classList.remove("is-loading");
    els.dimensions.textContent = "—";
    updateCopyButtons();
  }

  function showResult(data) {
    els.preview.src = data.svg_url;
    els.preview.alt = `公式预览：${data.formula || ""}`;
    els.preview.hidden = false;
    els.placeholder.hidden = true;
    els.placeholderText.textContent = PLACEHOLDER_TEXT;
    els.stage.classList.remove("is-stale");
    els.stage.classList.toggle("is-dark", isLightColor(data.color));
    els.dimensions.textContent = `${formatPt(data.width_pt)} × ${formatPt(data.height_pt)} pt · 透明`;
    els.downloadEmf.href = data.emf_url;
    els.downloadEmf.setAttribute("download", "mathformula.emf");
    els.resultActions.hidden = false;
    els.resultNote.hidden = false;
    els.resultInfo.textContent =
      `${formatPt(data.size_pt)} pt · ${data.display ? "展示样式" : "行内样式"} · ` +
      `${formatBytes(data.emf_bytes)}${data.cached ? " · 缓存命中" : ""}`;
    els.copyEmf.disabled = false;
    els.copyWord.disabled = false;
  }

  async function renderFormula(options = {}) {
    if (state.rendering) {
      return;
    }
    hideError();
    const tex = els.tex.value.trim();
    if (!tex) {
      showError("请输入一个 TeX 公式。");
      applyFailurePreview();
      els.tex.focus();
      return;
    }
    const size = readSizeInput();
    if (size === null) {
      showError(`字号必须是 ${MIN_SIZE}–${MAX_SIZE} pt 之间的数字。`);
      applyFailurePreview();
      els.size.focus();
      return;
    }

    const payload = {
      tex,
      size,
      display: currentDisplay(),
      color: els.color.value,
      preamble: els.preamble.value,
    };
    const requestRevision = state.revision;
    setBusy(true);
    try {
      const response = await fetch("/api/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await safeJson(response);
      if (!response.ok) {
        showError(data.error || "渲染失败。", data.log || "");
        applyFailurePreview();
        return;
      }
      if (state.revision !== requestRevision) {
        toast("输入已改变，请重新生成。");
        return;
      }

      state.result = data;
      showResult(data);
      saveSettings();
      addHistory(payload);

      if (options.autoCopy !== false && els.autoCopy.checked) {
        const copied = await copyCurrent("emf", { quiet: true, internal: true });
        if (copied) {
          toast(`已生成并复制 EMF · ${formatDimensions(data)}`);
        }
      } else {
        toast(`公式已生成 · ${formatDimensions(data)}`);
      }
    } catch (error) {
      showError(`无法连接本机 MathFormula 服务：${error.message}`);
      applyFailurePreview();
    } finally {
      setBusy(false);
    }
  }

  async function copyCurrent(mode, options = {}) {
    if (!state.result || state.copying) {
      return false;
    }
    if (!options.internal && state.rendering) {
      return false;
    }
    state.copying = true;
    updateCopyButtons();
    try {
      const response = await fetch("/api/copy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: state.result.token, mode }),
      });
      const data = await safeJson(response);
      if (!response.ok) {
        throw new Error(data.error || `复制失败（HTTP ${response.status}）`);
      }
      if (!options.quiet) {
        toast(
          mode === "word"
            ? "Word 行内公式已复制，粘贴后按基线对齐"
            : "EMF 已复制，可在 PowerPoint / Word 中粘贴",
        );
      }
      return true;
    } catch (error) {
      toast(`复制失败：${error.message}`, true);
      return false;
    } finally {
      state.copying = false;
      updateCopyButtons();
    }
  }

  function toast(message, isError = false) {
    window.clearTimeout(toastTimer);
    els.toast.textContent = message;
    els.toast.classList.toggle("is-error", Boolean(isError));
    els.toast.classList.add("is-visible");
    toastTimer = window.setTimeout(
      () => els.toast.classList.remove("is-visible"),
      isError ? 5000 : 3200,
    );
  }

  function formatPt(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return "—";
    }
    return number.toFixed(1);
  }

  function formatDimensions(data) {
    return `${formatPt(data.width_pt)} × ${formatPt(data.height_pt)} pt`;
  }

  function formatBytes(value) {
    const bytes = Number(value);
    if (!Number.isFinite(bytes) || bytes < 0) {
      return "—";
    }
    if (bytes < 1024) {
      return `${bytes} B`;
    }
    if (bytes < 1024 * 1024) {
      return `${(bytes / 1024).toFixed(1)} KB`;
    }
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  // ---- history ----------------------------------------------------------
  function loadHistory() {
    const loaded = readJson(HISTORY_KEY, []);
    if (!Array.isArray(loaded)) {
      return [];
    }
    return loaded
      .filter((entry) => entry && typeof entry.tex === "string")
      .slice(0, 8);
  }

  function entrySignature(entry) {
    return JSON.stringify([
      entry.tex,
      entry.size,
      entry.display,
      entry.color,
      entry.preamble || "",
    ]);
  }

  function addHistory(payload) {
    const entry = {
      tex: payload.tex,
      size: payload.size,
      display: payload.display,
      color: payload.color,
      preamble: payload.preamble || "",
      at: Date.now(),
    };
    const signature = entrySignature(entry);
    state.history = [
      entry,
      ...state.history.filter((item) => entrySignature(item) !== signature),
    ].slice(0, 8);
    writeJson(HISTORY_KEY, state.history);
    renderHistory();
  }

  function renderHistory() {
    els.recentWrap.hidden = state.history.length === 0;
    els.recentList.replaceChildren();
    state.history.forEach((entry, index) => {
      const snippet = entry.tex.replace(/\s+/g, " ").trim();
      const label = snippet.length > 60 ? `${snippet.slice(0, 60)}…` : snippet;
      const meta = `${formatPt(entry.size)} pt${entry.display === false ? " · 行内" : ""}`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "recent-item";
      button.dataset.index = String(index);
      button.textContent = `${label || "（空公式）"} · ${meta}`;
      button.title = entry.tex;
      button.setAttribute("aria-label", `重新载入公式：${label}`);
      els.recentList.append(button);
    });
  }

  function applyEntry(entry) {
    els.tex.value = typeof entry.tex === "string" ? entry.tex : "";
    els.size.value = isValidSize(Number(entry.size)) ? String(entry.size) : "24";
    setDisplay(entry.display !== false);
    els.color.value = /^#[0-9a-f]{6}$/i.test(entry.color || "") ? entry.color : "#000000";
    els.preamble.value = typeof entry.preamble === "string" ? entry.preamble : "";
    updateCount();
    updateColorLabel();
    updateSizePreset();
    updateStageTheme();
  }

  function loadHistoryEntry(index) {
    const entry = state.history[index];
    if (!entry) {
      return;
    }
    applyEntry(entry);
    touchOutput();
    renderFormula();
  }

  // ---- events -----------------------------------------------------------
  function bindEvents() {
    els.tex.addEventListener("input", () => {
      touchOutput();
      updateCount();
    });
    els.size.addEventListener("input", () => {
      touchOutput();
      updateSizePreset();
    });
    els.sizeDown.addEventListener("click", () => nudgeSize(-1));
    els.sizeUp.addEventListener("click", () => nudgeSize(1));
    els.color.addEventListener("input", () => {
      touchOutput();
      updateColorLabel();
      updateStageTheme();
    });
    els.preamble.addEventListener("input", touchOutput);
    els.autoCopy.addEventListener("change", saveSettings);

    document.querySelectorAll(".segment").forEach((button) => {
      button.addEventListener("click", () => {
        const display = button.dataset.display === "true";
        if (currentDisplay() === display) {
          return;
        }
        setDisplay(display);
        touchOutput();
      });
    });

    document.querySelectorAll(".preset").forEach((button) => {
      button.addEventListener("click", () => {
        setSize(Number(button.dataset.size));
      });
    });

    document.querySelectorAll(".example-chip").forEach((button) => {
      button.addEventListener("click", () => {
        const formula = EXAMPLES[button.dataset.example];
        if (!formula) {
          return;
        }
        els.tex.value = formula;
        touchOutput();
        updateCount();
        els.tex.focus();
        toast("示例已填入，点击“生成公式”");
      });
    });

    els.render.addEventListener("click", () => renderFormula());
    els.copyEmf.addEventListener("click", () => copyCurrent("emf"));
    els.copyWord.addEventListener("click", () => copyCurrent("word"));
    els.errorClose.addEventListener("click", hideError);

    els.recentList.addEventListener("click", (event) => {
      const item = event.target.closest(".recent-item");
      if (!item) {
        return;
      }
      loadHistoryEntry(Number(item.dataset.index));
    });
    els.clearHistory.addEventListener("click", () => {
      state.history = [];
      writeJson(HISTORY_KEY, []);
      renderHistory();
      toast("最近记录已清空");
    });

    els.preview.addEventListener("error", () => {
      if (!els.preview.getAttribute("src")) {
        return;
      }
      toast("预览图加载失败，请重新生成。", true);
    });

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        if (!state.rendering) {
          renderFormula();
        }
      }
    });
  }

  function setSize(value) {
    if (!isValidSize(value)) {
      return;
    }
    els.size.value = String(value);
    els.size.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function nudgeSize(delta) {
    let current = Number(els.size.value);
    if (!isValidSize(current)) {
      current = 24;
    }
    const next = Math.min(MAX_SIZE, Math.max(MIN_SIZE, current + delta));
    setSize(next);
  }

  boot();
})();
