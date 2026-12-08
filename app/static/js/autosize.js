/* 多行文本框自适应高度：随内容增长，最高 60vh，隐藏纵向滚动条。 */
(function () {
  const MAX_VIEWPORT_RATIO = 0.6;
  const MIN_HEIGHT = 80;

  function resize(textarea) {
    if (!textarea || textarea.tagName !== "TEXTAREA") return;
    textarea.classList.add("auto-resize");

    const maxHeight = Math.max(
      MIN_HEIGHT,
      Math.floor(window.innerHeight * MAX_VIEWPORT_RATIO)
    );

    textarea.style.height = "auto";
    const needed = textarea.scrollHeight + 2;
    const next = Math.min(Math.max(needed, MIN_HEIGHT), maxHeight);
    textarea.style.height = next + "px";
    textarea.classList.toggle("is-capped", needed > maxHeight);
  }

  function resizeAll(root) {
    (root || document).querySelectorAll("textarea").forEach(resize);
  }

  window.autosizeAll = resizeAll;

  document.addEventListener("input", function (event) {
    if (event.target && event.target.tagName === "TEXTAREA") {
      resize(event.target);
    }
  });

  window.addEventListener("resize", function () {
    resizeAll(document);
  });

  document.addEventListener("DOMContentLoaded", function () {
    resizeAll(document);
  });

  window.addEventListener("load", function () {
    resizeAll(document);
  });

  document.addEventListener("shown.bs.modal", function (event) {
    resizeAll(event.target);
  });
})();
