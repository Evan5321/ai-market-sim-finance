/* 输入内容实时持久化：localStorage 立即保存 + 服务端防抖同步。 */
(function () {
  const cfg = window.TEST_PROJECT;
  if (!cfg || !cfg.id) return;

  const form = document.querySelector('form[data-autosave="true"]');
  if (!form) return;

  const statusEl = document.getElementById("autosaveStatus");
  const undoBtn = document.getElementById("autosaveUndo");
  const storageKey = "tp:" + cfg.id + ":state";
  const step = cfg.step;

  let serverRevision = Number(cfg.revision || 0);
  let dirty = false;
  let syncing = false;
  let syncPending = false;
  let debounceTimer = null;
  let retryTimer = null;
  let lastStateJson = "";

  function setStatus(text, cls) {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.className = "badge " + (cls || "text-bg-success");
  }

  function readLocal() {
    try {
      return JSON.parse(localStorage.getItem(storageKey) || "null");
    } catch (err) {
      return null;
    }
  }

  function writeLocal(state, revision, isDirty) {
    try {
      localStorage.setItem(storageKey, JSON.stringify({
        state: state,
        revision: revision,
        dirty: isDirty,
        savedAt: new Date().toISOString()
      }));
    } catch (err) {
      /* 本地存储不可用时仍保留服务端同步 */
    }
  }

  function fieldKey(name) {
    return name.replace(/\[\]$/, "");
  }

  function collect() {
    const data = {};
    const controls = Array.from(form.querySelectorAll("[name]")).filter(function (el) {
      return el.tagName !== "BUTTON" && el.type !== "hidden" && el.type !== "submit";
    });

    controls.forEach(function (el) {
      const key = fieldKey(el.name);
      if (el.type === "checkbox") {
        if (!Array.isArray(data[key])) data[key] = [];
        if (el.checked) data[key].push(el.value);
        return;
      }
      if (el.type === "radio") {
        if (el.checked) data[key] = el.value;
        return;
      }
      if (el.name.endsWith("[]")) {
        if (!Array.isArray(data[key])) data[key] = [];
        if (el.value && el.value.trim()) data[key].push(el.value);
        return;
      }
      data[key] = el.value;
    });
    return data;
  }

  function apply(state) {
    if (!state || typeof state !== "object") return;

    const byName = {};
    form.querySelectorAll("[name]").forEach(function (el) {
      if (el.type === "hidden") return;
      const key = fieldKey(el.name);
      (byName[key] = byName[key] || []).push(el);
    });

    Object.keys(byName).forEach(function (name) {
      let value;
      if (name in state) {
        value = state[name];
      } else if ((name + "[]") in state) {
        // 兼容旧版本带 [] 后缀的本地缓存
        value = state[name + "[]"];
      } else {
        return;
      }
      const els = byName[name];

      const radios = els.filter(function (el) { return el.type === "radio"; });
      if (radios.length) {
        const target = Array.isArray(value) ? value[0] : value;
        radios.forEach(function (el) {
          el.checked = String(el.value) === String(target);
        });
        return;
      }

      const checkboxes = els.filter(function (el) { return el.type === "checkbox"; });
      if (checkboxes.length) {
        const values = (Array.isArray(value) ? value : [value]).map(String);
        checkboxes.forEach(function (el) {
          el.checked = values.indexOf(String(el.value)) !== -1;
        });
        const checkboxValues = new Set(checkboxes.map(function (el) { return String(el.value); }));
        const customValues = values.filter(function (item) { return !checkboxValues.has(item); });
        els.filter(function (el) { return el.tagName === "TEXTAREA"; }).forEach(function (el) {
          el.value = customValues.join("\n");
        });
        return;
      }

      els.forEach(function (el) {
        if (el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.tagName === "INPUT") {
          el.value = Array.isArray(value) ? (value[0] || "") : (value == null ? "" : value);
        }
      });
    });

    if (window.autosizeAll) window.autosizeAll(form);
  }

  function scheduleSync(delay) {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(syncNow, delay == null ? 600 : delay);
  }

  function onChange() {
    const state = collect();
    const json = JSON.stringify(state);
    if (json === lastStateJson) return;
    lastStateJson = json;
    dirty = true;
    writeLocal(state, serverRevision, true);
    setStatus("本地已保存", "text-bg-info");
    scheduleSync();
  }

  async function syncNow() {
    if (!dirty) return;
    if (syncing) {
      syncPending = true;
      return;
    }

    syncing = true;
    syncPending = false;
    const state = collect();
    const sentJson = JSON.stringify(state);
    setStatus("同步中…", "text-bg-secondary");

    try {
      const resp = await fetch(cfg.autosaveUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          step: step,
          fields: state,
          saved_at: new Date().toISOString()
        })
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) throw new Error(data.error || "自动保存失败");

      serverRevision = Number(data.revision || serverRevision);
      const latestJson = JSON.stringify(collect());
      const stillDirty = latestJson !== sentJson;
      dirty = stillDirty;
      writeLocal(JSON.parse(latestJson), serverRevision, stillDirty);
      lastStateJson = latestJson;
      setStatus(stillDirty ? "本地已保存" : "已同步", stillDirty ? "text-bg-info" : "text-bg-success");
      if (undoBtn && typeof data.undo_available !== "undefined") {
        undoBtn.disabled = !data.undo_available;
      }
      if (stillDirty) scheduleSync(200);
    } catch (err) {
      setStatus("仅本地保存，等待重试", "text-bg-warning");
      clearTimeout(retryTimer);
      retryTimer = setTimeout(syncNow, 3000);
    } finally {
      syncing = false;
      if (syncPending && dirty) scheduleSync(100);
    }
  }

  function flush() {
    if (!dirty) return;
    const body = JSON.stringify({ step: step, fields: collect() });
    try {
      if (navigator.sendBeacon) {
        navigator.sendBeacon(
          cfg.autosaveUrl,
          new Blob([body], { type: "application/json" })
        );
      } else {
        fetch(cfg.autosaveUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: body,
          keepalive: true
        });
      }
    } catch (err) {
      /* 页面即将卸载时无法再处理失败 */
    }
  }

  if (undoBtn) {
    undoBtn.addEventListener("click", async function () {
      const message = dirty
        ? "撤销会丢弃尚未同步的本地修改，确定继续？"
        : "确定撤销上次自动保存吗？";
      if (!window.confirm(message)) return;
      try {
        const resp = await fetch(cfg.undoUrl, { method: "POST" });
        if (!resp.ok) {
          const data = await resp.json().catch(function () { return {}; });
          throw new Error(data.error || "撤销失败");
        }
        localStorage.removeItem(storageKey);
        window.location.reload();
      } catch (err) {
        window.alert(err.message || "撤销失败，请稍后重试");
      }
    });
  }

  const local = readLocal();
  const serverState = (cfg.state && cfg.state[step]) || {};

  if (!local) {
    apply(serverState);
    writeLocal(serverState, serverRevision, false);
  } else if (Number(local.revision) < serverRevision) {
    // 服务端更新（例如撤销）优先于旧本地缓存
    apply(serverState);
    writeLocal(serverState, serverRevision, false);
  } else if (Number(local.revision) > serverRevision || local.dirty) {
    // 本地有尚未同步的新内容，先恢复再补同步
    apply(local.state || {});
    dirty = true;
    serverRevision = Number(local.revision || serverRevision);
    setStatus("本地已保存", "text-bg-info");
    scheduleSync(300);
  } else {
    apply(serverState);
    writeLocal(serverState, serverRevision, false);
  }

  form.addEventListener("input", onChange);
  form.addEventListener("change", onChange);
  window.addEventListener("pagehide", flush);
  window.addEventListener("beforeunload", flush);

  lastStateJson = JSON.stringify(collect());
  if (window.autosizeAll) window.autosizeAll(form);
})();
