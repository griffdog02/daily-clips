// Small progressive enhancements. Every action also works without JavaScript.
(function () {
  function status(btn, text) {
    var s = btn.parentElement.querySelector(".copy-status") || btn.closest("section").querySelector(".copy-status");
    if (s) s.textContent = text;
  }
  function selectAndCopy(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var sel = window.getSelection();
    sel.removeAllRanges(); sel.addRange(range);
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    sel.removeAllRanges();
    return ok;
  }

  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-copy-text],[data-copy-html]");
    if (!btn) return;
    if (btn.dataset.copyText) {
      var ta = document.querySelector(btn.dataset.copyText);
      var text = ta.value;
      var fallback = function () {
        ta.classList.remove("visually-hidden"); ta.select();
        var ok = document.execCommand("copy");
        ta.classList.add("visually-hidden");
        status(btn, ok ? "Copied! Now paste it into ChatGPT or Copilot." : "Copy was blocked - use Download as file instead.");
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          status(btn, "Copied! Now paste it into ChatGPT or Copilot.");
        }, fallback);
      } else { fallback(); }
      return;
    }
    var el = document.querySelector(btn.dataset.copyHtml);
    if (navigator.clipboard && window.ClipboardItem) {
      var item = new ClipboardItem({
        "text/html": new Blob([el.innerHTML], { type: "text/html" }),
        "text/plain": new Blob([el.innerText], { type: "text/plain" })
      });
      navigator.clipboard.write([item]).then(
        function () { status(btn, "Copied - paste into Constant Contact."); },
        function () { status(btn, selectAndCopy(el) ? "Copied." : "Copy blocked - select the preview and press Ctrl+C."); });
    } else {
      status(btn, selectAndCopy(el) ? "Copied." : "Copy blocked - select the preview and press Ctrl+C.");
    }
  });

  // Model picker: switching the dropdown reloads the page for that model.
  document.addEventListener("change", function (ev) {
    var form = ev.target.closest("form[data-autosubmit]");
    if (form && ev.target.tagName === "SELECT") form.submit();
  });

  // Confirm bulk actions.
  document.addEventListener("submit", function (ev) {
    var msg = ev.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) ev.preventDefault();
  });

  // Keyboard shortcuts on the article page: I include, X exclude, arrows move.
  if (document.body.classList.contains("page-article")) {
    document.addEventListener("keydown", function (ev) {
      var t = ev.target;
      if (ev.ctrlKey || ev.metaKey || ev.altKey || /INPUT|TEXTAREA|SELECT/.test(t.tagName)) return;
      var key = ev.key.length === 1 ? ev.key.toLowerCase() : ev.key;
      var el = document.querySelector('[data-key="' + key + '"]');
      if (!el) return;
      ev.preventDefault();
      if (el.tagName === "SUMMARY") { el.parentElement.open = true; el.parentElement.querySelector("button[type=submit]").focus(); }
      else el.click();
    });
  }

  // Live collection progress on the Today page.
  var poll = document.querySelector("[data-poll]");
  if (poll) {
    var fill = poll.querySelector("[data-progress-fill]"), txt = poll.querySelector("[data-progress-text]");
    var kind = null;
    var tick = function () {
      fetch(poll.dataset.poll, { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (s) {
        if (!s.running && s.status !== "collecting") { window.location.reload(); return; }
        // Collection hands over to AI drafting: reload so the page shows the new phase.
        if (kind && s.kind && s.kind !== kind) { window.location.reload(); return; }
        kind = s.kind || kind;
        if (s.detail) txt.textContent = s.detail;
        if (s.total > 0) { fill.classList.remove("indeterminate"); fill.style.width = Math.round(100 * s.done / s.total) + "%"; }
        else { fill.classList.add("indeterminate"); fill.style.width = ""; }
        setTimeout(tick, 1200);
      }).catch(function () { setTimeout(tick, 3000); });
    };
    setTimeout(tick, 800);
  }
})();

// Bulk selection on the review grid: count, select-all, highlight, enable buttons.
(function () {
  var form = document.querySelector("form[data-bulk]");
  if (!form) return;
  var boxes = function () { return Array.prototype.slice.call(document.querySelectorAll('input[name="ids"][form="bulk-form"]')); };
  var all = form.querySelector("[data-select-all]");
  var label = form.querySelector("[data-selected-count]");
  var buttons = form.querySelectorAll("[data-needs-selection]");
  var update = function () {
    var list = boxes(), n = list.filter(function (b) { return b.checked; }).length;
    list.forEach(function (b) { b.closest(".art-card").classList.toggle("selected", b.checked); });
    label.textContent = n ? n + " selected" : "Select cards to act on several at once";
    form.classList.toggle("has-selection", n > 0);
    buttons.forEach(function (btn) { btn.disabled = n === 0; });
    all.checked = n > 0 && n === list.length;
    all.indeterminate = n > 0 && n < list.length;
  };
  all.addEventListener("change", function () { boxes().forEach(function (b) { b.checked = all.checked; }); update(); });
  document.addEventListener("change", function (ev) { if (ev.target.matches('input[name="ids"][form="bulk-form"]')) update(); });
  form.addEventListener("submit", function (ev) {
    var n = boxes().filter(function (b) { return b.checked; }).length;
    var action = ev.submitter ? ev.submitter.value : "";
    if (action === "exclude" && !window.confirm("Exclude " + n + " article(s) as \"" + form.reason.value + "\"?")) ev.preventDefault();
  });
  update();
})();
