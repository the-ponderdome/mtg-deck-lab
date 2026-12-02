// Let Me Check That Deck: a little plain JavaScript on top of server-rendered pages.
(function () {
  "use strict";

  // ---- card search: results update as you type
  const form = document.getElementById("search");
  const results = document.getElementById("results");
  if (form && results) {
    let timer = null;
    let inflight = null;
    const params = () => {
      const p = new URLSearchParams(new FormData(form));
      for (const [k, v] of [...p.entries()]) if (!v || (k === "cm" && v === "any")) p.delete(k, v);
      return p;
    };
    const run = () => {
      const p = params();
      if (inflight) inflight.abort();
      inflight = new AbortController();
      fetch("/results?" + p, { signal: inflight.signal })
        .then((r) => r.text())
        .then((html) => {
          results.innerHTML = html;
          const qs = p.toString();
          history.replaceState(null, "", qs ? "/?" + qs : "/");
        })
        .catch(() => {});
    };
    const later = (ms) => {
      clearTimeout(timer);
      timer = setTimeout(run, ms);
    };
    form.addEventListener("input", (e) => later(e.target.type === "search" || e.target.type === "text" ? 180 : 0));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      clearTimeout(timer);
      run();
      const box = form.querySelector("input[name=q]");
      if (box && matchMedia("(max-width: 700px)").matches) box.blur(); // hide the phone keyboard
    });
    results.addEventListener("click", (e) => {
      const btn = e.target.closest("button.more");
      if (!btn) return;
      btn.disabled = true;
      btn.textContent = "Loading…";
      fetch(btn.dataset.more)
        .then((r) => r.text())
        .then((html) => {
          const tmp = document.createElement("div");
          tmp.innerHTML = html;
          const grid = results.querySelector(".grid");
          tmp.querySelectorAll(".grid > *").forEach((el) => grid.appendChild(el));
          const next = tmp.querySelector("button.more");
          if (next) btn.replaceWith(next);
          else btn.remove();
        });
    });
  }
  document.querySelectorAll("details[data-open-wide]").forEach((d) => {
    if (matchMedia("(min-width: 800px)").matches) d.open = true;
  });

  // ---- deck check
  const deckForm = document.getElementById("deckform");
  if (deckForm) {
    const area = deckForm.querySelector("textarea[name=deck]");
    const cmd = deckForm.querySelector("input[name=commander]");
    const cmdField = deckForm.querySelector("[data-commander-only]");
    const formatOf = () => (deckForm.querySelector("input[name=format]:checked") || {}).value;
    const showCmd = () => (cmdField.hidden = formatOf() !== "commander");
    const KEY = "mtg-deck-lab:deck";

    // Bring back the last deck when the page opens empty.
    if (!area.value.trim()) {
      try {
        const saved = JSON.parse(localStorage.getItem(KEY) || "null");
        if (saved && saved.deck) {
          area.value = saved.deck;
          cmd.value = saved.commander || "";
          const radio = deckForm.querySelector(`input[name=format][value="${saved.format}"]`);
          if (radio) radio.checked = true;
        }
      } catch (_) {}
    }
    const save = () => {
      try {
        localStorage.setItem(KEY, JSON.stringify({ deck: area.value, commander: cmd.value, format: formatOf() }));
      } catch (_) {}
    };
    showCmd();
    deckForm.addEventListener("change", () => {
      showCmd();
      save();
    });
    deckForm.addEventListener("submit", save);
    area.addEventListener("input", save);

    document.getElementById("clear-deck").addEventListener("click", () => {
      area.value = "";
      cmd.value = "";
      save();
      const report = document.getElementById("report");
      if (report) report.remove();
      area.focus();
    });

    // Commander name suggestions.
    const list = document.getElementById("cmd-names");
    let t = null;
    cmd.addEventListener("input", () => {
      clearTimeout(t);
      const q = cmd.value.split(/\s+\+\s+|\|/).pop().trim();
      if (q.length < 2) return;
      t = setTimeout(() => {
        fetch("/api/names?q=" + encodeURIComponent(q))
          .then((r) => r.json())
          .then((names) => {
            list.innerHTML = "";
            names.forEach((n) => {
              const o = document.createElement("option");
              o.value = n;
              list.appendChild(o);
            });
          });
      }, 150);
    });

    document.addEventListener("click", (e) => {
      const pick = e.target.closest("button.pick-cmd");
      if (pick) {
        cmd.value = pick.dataset.name;
        save();
        deckForm.requestSubmit();
        return;
      }
      const fix = e.target.closest("button.fix");
      if (fix) {
        const from = fix.dataset.from;
        const to = fix.dataset.to;
        if (cmd.value.includes(from)) cmd.value = cmd.value.replace(from, to);
        const lines = area.value.split("\n");
        const i = lines.findIndex((l) => l.includes(from));
        if (i >= 0) lines[i] = lines[i].replace(from, to);
        area.value = lines.join("\n");
        save();
        deckForm.requestSubmit();
      }
    });
  }
})();
