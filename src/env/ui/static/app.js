// Small, delegated behaviour of the UI (survives every htmx swap). No framework, no build step.
(function () {
  "use strict";

  // ADR 0014 review list: show one item at a time — its card in the viewer and its buttons in the action bar.
  // Drawers (edit / ask for a change) open with data-toggle and scroll into view.
  document.addEventListener("click", function (ev) {
    const show = ev.target.closest("[data-show]");
    if (show) {
      const root = show.closest(".gate") || show.closest(".review");
      root.querySelectorAll("[data-show]").forEach(b => b.classList.toggle("active", b === show));
      root.querySelectorAll("[data-item]").forEach(c => c.hidden = c.dataset.item !== show.dataset.show);
      root.querySelectorAll("[data-bar]").forEach(c => c.hidden = c.dataset.bar !== show.dataset.show);
      const card = root.querySelector('[data-item="' + CSS.escape(show.dataset.show) + '"]');
      if (card) {
        card.dispatchEvent(new Event("review:shown", {bubbles: true}));
        const viewer = card.closest(".viewer");
        if (viewer && card.getBoundingClientRect().top < viewer.getBoundingClientRect().top) card.scrollIntoView({block: "start"});
      }
      return;
    }
    const tog = ev.target.closest("[data-toggle]");
    if (tog) {
      const d = document.getElementById(tog.dataset.toggle);
      if (!d) return;
      d.hidden = !d.hidden;
      tog.classList.toggle("pressed", !d.hidden);
      if (!d.hidden) {
        d.scrollIntoView({block: "nearest", behavior: motion() ? "smooth" : "auto"});
        const f = d.querySelector("textarea, input[type=text]");
        if (f) f.focus({preventScroll: true});
      }
    }
  });

  window.selectTab = function (btn) {
    btn.parentNode.querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    // the "Use cases" tab opens the row of its sequence diagrams; any other main tab closes it
    const nav = btn.parentNode; if (nav.classList.contains("sub")) return;
    const sub = nav.parentNode.querySelector(':scope > nav.tabs.sub[data-sub="uc"]');
    if (!sub) return;
    sub.hidden = btn.dataset.group !== "uc";
    if (!sub.hidden) sub.querySelectorAll("button").forEach((b, i) => b.classList.toggle("active", i === 0));
  };

  // C5 navigation: any link to "#ID" inside a design area (SVG element, trace comment, test table) shows that
  // element and its traces in the area's own #element pane.
  document.addEventListener("click", function (ev) {
    const a = ev.target.closest("a"); const design = ev.target.closest(".design");
    if (!a || !design) return;
    const href = a.getAttribute("href") || a.getAttribute("xlink:href") || "";
    const m = href.match(/^#([A-Z]{2,4}-\d{3,})$/); if (!m) return;
    const pane = design.querySelector("#element");
    if (!pane) return;
    ev.preventDefault();
    htmx.ajax("GET", "/runs/" + design.dataset.rid + "/element/" + m[1], {target: pane}).then(function () {
      pane.scrollIntoView({block: "nearest", behavior: motion() ? "smooth" : "auto"});
    });
  });

  function motion() { return !window.matchMedia("(prefers-reduced-motion: reduce)").matches; }

  // Phase browsing: a done phase opens read-only in #browse on top of the live #panel, which keeps updating
  // underneath (and keeps whatever the developer typed). The current phase or "back" returns to it.
  let browsing = null;
  const panel = () => document.getElementById("panel"), browse = () => document.getElementById("browse");

  function mark() {  // the sidebar is re-rendered out-of-band on every panel refresh: re-apply the browse state
    document.querySelectorAll("#stepper [data-phase]").forEach(b => b.classList.toggle("viewing", b.dataset.phase === browsing));
    document.body.classList.toggle("is-browsing", !!browsing);
  }
  function back() {
    browsing = null;
    if (browse()) { browse().hidden = true; browse().innerHTML = ""; }
    if (panel()) panel().hidden = false;
    document.querySelectorAll(".phases .live-news").forEach(e => e.classList.remove("live-news"));
    mark();
  }
  document.addEventListener("click", function (ev) {
    if (ev.target.closest("[data-back], #stepper [data-live]")) { back(); return; }
    const p = ev.target.closest("#stepper [data-phase][hx-get]");
    if (p) { browsing = p.dataset.phase; mark(); }
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && browsing) back(); });
  document.body.addEventListener("htmx:afterSwap", function (ev) {
    const t = ev.detail.target;
    if (t && t.id === "browse") { t.hidden = false; panel().hidden = true; t.querySelector(".viewer")?.scrollTo(0, 0); mark(); }
    if (t && t.id === "panel" && browsing) {  // the live gate changed while the developer was looking elsewhere
      document.querySelector("#stepper [data-live]")?.classList.add("live-news");
    }
  });
  document.body.addEventListener("htmx:oobAfterSwap", mark);
  document.body.addEventListener("htmx:responseError", function (ev) {
    if (ev.detail.target && ev.detail.target.id === "browse") { browsing = null; mark(); }
  });

  // Activity feed: follow new events while the developer is at the bottom of it.
  document.body.addEventListener("htmx:sseBeforeMessage", function (ev) {
    const feed = ev.target;
    if (feed && feed.classList && feed.classList.contains("feed")) feed.dataset.follow = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40 ? "1" : "";
  });
  document.body.addEventListener("htmx:sseMessage", function (ev) {
    const feed = ev.target;
    if (feed && feed.dataset && feed.dataset.follow) feed.scrollTop = feed.scrollHeight;
  });
})();
