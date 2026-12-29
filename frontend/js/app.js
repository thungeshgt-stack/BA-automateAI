/* ==========================================================================
   GT Automate AI — app core: view registry, hash router, shell behaviour.
   View modules loaded after this file call GT.registerView(name, definition).
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;

  var views = {};
  var state = {
    aiStatus: null,
    aiStatusPromise: null,
    pendingIntent: null,
    prefillPrompt: null,
    route: null,
    param: null,
    currentDef: null,
  };
  var cleanup = null;
  var renderSeq = 0;
  var lastFocusBeforeModal = null;

  /* ---------------------------------------------------------------------- */
  /* Registry + navigation helpers                                          */
  /* ---------------------------------------------------------------------- */

  function registerView(name, definition) {
    views[name] = definition;
  }

  function navigate(hash) {
    if (location.hash === hash) {
      handleRoute();
    } else {
      location.hash = hash;
    }
  }

  function reload() {
    handleRoute();
  }

  function requestIntent(name) {
    state.pendingIntent = name;
  }

  function consumeIntent(name) {
    if (state.pendingIntent === name) {
      state.pendingIntent = null;
      return true;
    }
    return false;
  }

  function prefillPrompt(text) {
    state.prefillPrompt = text;
  }

  function consumePrompt() {
    var text = state.prefillPrompt;
    state.prefillPrompt = null;
    return text;
  }

  /* ---------------------------------------------------------------------- */
  /* AI status (shared by sidebar, topbar and views)                        */
  /* ---------------------------------------------------------------------- */

  function paintAiStatus(status) {
    var dot1 = document.getElementById("sidebarAiDot");
    var text1 = document.getElementById("sidebarAiText");
    var dot2 = document.getElementById("topbarAiDot");
    var text2 = document.getElementById("topbarAiText");
    if (status && status.configured) {
      [dot1, dot2].forEach(function (d) { if (d) { d.className = "status-dot ok"; } });
      if (text1) text1.textContent = "AI ready · " + (status.provider_label || status.provider || "Provider");
      if (text2) text2.textContent = (status.provider_label || status.provider || "AI") + " · " + (status.model || "");
    } else {
      [dot1, dot2].forEach(function (d) { if (d) { d.className = "status-dot bad"; } });
      if (text1) text1.textContent = "AI key not configured";
      if (text2) text2.textContent = "AI not configured";
    }
  }

  async function refreshAiStatus() {
    try {
      var status = await api.get("/api/ai/status");
      state.aiStatus = status;
      paintAiStatus(status);
      return status;
    } catch (err) {
      state.aiStatus = { configured: false, message: err.message, unreachable: true };
      var dot1 = document.getElementById("sidebarAiDot");
      var dot2 = document.getElementById("topbarAiDot");
      [dot1, dot2].forEach(function (d) { if (d) { d.className = "status-dot bad"; } });
      var text1 = document.getElementById("sidebarAiText");
      var text2 = document.getElementById("topbarAiText");
      if (text1) text1.textContent = "Server unreachable";
      if (text2) text2.textContent = "Offline";
      return state.aiStatus;
    }
  }

  async function ensureAiStatus() {
    if (state.aiStatus) return state.aiStatus;
    if (!state.aiStatusPromise) {
      state.aiStatusPromise = refreshAiStatus().finally(function () { state.aiStatusPromise = null; });
    }
    return state.aiStatusPromise;
  }

  /* ---------------------------------------------------------------------- */
  /* Shell: sidebar, topbar, hash routing                                   */
  /* ---------------------------------------------------------------------- */

  function closeSidebar() {
    document.body.classList.remove("sidebar-open");
  }

  function parseHash() {
    var raw = location.hash.replace(/^#\/?/, "");
    var query = {};
    var qi = raw.indexOf("?");
    if (qi !== -1) {
      raw.slice(qi + 1).split("&").forEach(function (pair) {
        if (!pair) return;
        var bits = pair.split("=");
        query[decodeURIComponent(bits[0])] = decodeURIComponent(bits.slice(1).join("=") || "");
      });
      raw = raw.slice(0, qi);
    }
    var segments = raw.split("/").filter(Boolean).map(function (seg) {
      try { return decodeURIComponent(seg); } catch (err) { return seg; }
    });
    return { name: segments[0] || "overview", param: segments[1] || null, query: query };
  }

  function setActiveNav(name) {
    document.querySelectorAll("#mainNav .nav-item").forEach(function (link) {
      var active = link.dataset.route === name;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }

  function notFoundTemplate() {
    return (
      '<div class="card"><div class="card-body">' +
      ui.emptyState({
        icon: "search",
        title: "Page not found",
        text: "The address “" + location.hash + "” does not match any screen in GT Automate AI.",
        actions: '<a class="btn btn-primary" href="#/overview">' + ui.icon("grid") + "Go to Overview</a>",
      }) +
      "</div></div>"
    );
  }

  async function handleRoute() {
    var parsed = parseHash();
    var def = views[parsed.name];
    var viewRoot = document.getElementById("view");
    if (!viewRoot) return;

    closeSidebar();
    if (typeof cleanup === "function") {
      try { cleanup(); } catch (err) { console.error("View cleanup failed", err); }
    }
    cleanup = null;

    state.route = parsed.name;
    state.param = parsed.param;
    state.currentDef = def || null;

    var title = def ? def.title : "Not found";
    var subtitle = def ? (typeof def.subtitle === "function" ? def.subtitle(parsed) : def.subtitle) : "Unknown page";
    setActiveNav(def ? parsed.name : "");
    document.getElementById("pageTitle").textContent = title;
    document.getElementById("pageSubtitle").textContent = subtitle || "";
    document.title = title + " · GT Automate AI";

    var seq = ++renderSeq;
    viewRoot.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading ' + ui.esc(title) + "…</span></div>";

    if (!def) {
      viewRoot.innerHTML = notFoundTemplate();
      return;
    }

    // Fresh host per route: async work for a previous view can detect it is
    // stale with `host.isConnected === false` and avoid overwriting the page.
    var host = document.createElement("div");
    host.className = "view-inner";
    viewRoot.innerHTML = "";
    viewRoot.appendChild(host);

    try {
      var maybeCleanup = await def.render(host, { param: parsed.param, query: parsed.query });
      if (seq !== renderSeq) {
        if (typeof maybeCleanup === "function") maybeCleanup();
        return;
      }
      cleanup = typeof maybeCleanup === "function" ? maybeCleanup : null;
    } catch (err) {
      if (seq !== renderSeq || !host.isConnected) return;
      console.error("View render failed:", err);
      host.innerHTML =
        '<div class="banner banner-danger" role="alert">' +
          ui.icon("alertTriangle") +
          '<div class="banner-body"><div class="banner-title">This screen could not be loaded</div>' +
          '<div class="banner-text">' + ui.esc(err && err.message ? err.message : String(err)) + "</div>" +
          '<div class="banner-actions"><button type="button" class="btn btn-secondary btn-sm" id="routeRetryBtn">' + ui.icon("refresh") + "Try again</button></div></div>" +
        "</div>";
      var retry = host.querySelector("#routeRetryBtn");
      if (retry) retry.addEventListener("click", reload);
    }
  }

  function initShell() {
    ui.hydrateStaticIcons();

    var menuBtn = document.getElementById("menuBtn");
    var overlay = document.getElementById("sidebarOverlay");
    if (menuBtn) menuBtn.addEventListener("click", function () { document.body.classList.toggle("sidebar-open"); });
    if (overlay) overlay.addEventListener("click", closeSidebar);

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeSidebar();
    });

    var refreshBtn = document.getElementById("refreshBtn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", function () {
        var ico = refreshBtn.querySelector("svg");
        if (ico) {
          ico.style.transition = "transform 0.5s ease";
          ico.style.transform = "rotate(360deg)";
          setTimeout(function () { ico.style.transition = "none"; ico.style.transform = "none"; }, 550);
        }
        handleRoute();
      });
    }

    // Keep the AI pill fresh when returning to the tab.
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) refreshAiStatus();
    });

    if (!location.hash) {
      history.replaceState(null, "", "#/overview");
    }
    window.addEventListener("hashchange", handleRoute);
    refreshAiStatus();
    api.get("/api/meta").then(function (meta) {
      var v = document.getElementById("sidebarVersion");
      if (v && meta && meta.version) v.textContent = "v" + meta.version;
    }).catch(function () { /* keep the version from index.html if meta is unreachable */ });
    handleRoute();
  }

  /* ---------------------------------------------------------------------- */
  /* Public namespace                                                       */
  /* ---------------------------------------------------------------------- */

  GT.views = views;
  GT.state = state;
  GT.registerView = registerView;
  GT.navigate = navigate;
  GT.reload = reload;
  GT.handleRoute = handleRoute;
  GT.requestIntent = requestIntent;
  GT.consumeIntent = consumeIntent;
  GT.prefillPrompt = prefillPrompt;
  GT.consumePrompt = consumePrompt;
  GT.refreshAiStatus = refreshAiStatus;
  GT.ensureAiStatus = ensureAiStatus;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initShell);
  } else {
    initShell();
  }
})();
