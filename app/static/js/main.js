// 前端交互入口：用户画像浏览器 + 各步骤表单提交逻辑
"use strict";

(function () {
  console.log("ai-market-sim-finance frontend loaded");

  const browserModal = document.getElementById("personaBrowserModal");
  if (!browserModal) return;

  const listEl = document.getElementById("personaBrowserList");
  const loadingEl = document.getElementById("personaBrowserLoading");
  const emptyEl = document.getElementById("personaBrowserEmpty");
  const errorEl = document.getElementById("personaBrowserError");
  const confirmBtn = document.getElementById("personaBrowserConfirm");
  let selectedProfileId = null;

  // 模态框打开时加载画像库列表
  browserModal.addEventListener("show.bs.modal", async function () {
    selectedProfileId = null;
    confirmBtn.disabled = true;
    emptyEl.classList.add("d-none");
    errorEl.classList.add("d-none");
    listEl.innerHTML = "";
    loadingEl.classList.remove("d-none");

    try {
      const resp = await fetch("/api/persona/list");
      const data = await resp.json();
      loadingEl.classList.add("d-none");

      if (!resp.ok) {
        showError(data.error || "加载画像库失败");
        return;
      }
      if (!data.profiles || data.profiles.length === 0) {
        emptyEl.classList.remove("d-none");
        return;
      }
      renderList(data.profiles);
    } catch (err) {
      loadingEl.classList.add("d-none");
      showError("网络错误：" + err.message);
    }
  });

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.classList.remove("d-none");
  }

  function renderList(profiles) {
    profiles.forEach((p) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "list-group-item list-group-item-action d-flex justify-content-between align-items-start";
      item.dataset.profileId = p.profile_id;

      item.innerHTML =
        '<div>' +
        '<div class="fw-bold">' + escapeHtml(p.profile_id) + "</div>" +
        '<div class="text-muted small">' +
        (p.project_id ? "项目 " + escapeHtml(p.project_id) : "无项目") +
        " · " + (p.persona_count || 0) + " 个画像" +
        "</div>" +
        "</div>" +
        '<span class="badge text-bg-light">' +
        (p.vendor ? escapeHtml(p.vendor) : "unknown") +
        "</span>";

      item.addEventListener("click", function () {
        document.querySelectorAll("#personaBrowserList .active").forEach((el) => el.classList.remove("active"));
        item.classList.add("active");
        selectedProfileId = p.profile_id;
        confirmBtn.disabled = false;
      });

      listEl.appendChild(item);
    });
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // 确认：将所选画像 ID 写入复用表单并提交（优先专用表单，回退到 /step3 表单）
  confirmBtn.addEventListener("click", function () {
    if (!selectedProfileId) return;
    const form =
      document.getElementById("personaReuseForm") ||
      document.querySelector('form[action="/step3"]');
    if (!form) return;

    let hidden = form.querySelector('input[name="selected_profile_id"]');
    if (!hidden) {
      hidden = document.createElement("input");
      hidden.type = "hidden";
      hidden.name = "selected_profile_id";
      form.appendChild(hidden);
    }
    hidden.value = selectedProfileId;

    const modal = bootstrap.Modal.getInstance(browserModal);
    if (modal) modal.hide();
    form.submit();
  });
})();
