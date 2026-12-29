/* ==========================================================================
   View: Settings — live configuration read from the backend + AI test.
   Endpoints: GET /api/settings, GET /api/health, POST /api/ai/test
   Read-only by design: secrets live in backend .env and are never exposed.
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  function infoRow(label, valueHtml) {
    return '<div class="info-row"><dt>' + esc(label) + "</dt><dd>" + valueHtml + "</dd></div>";
  }

  function boolBadge(value, yesLabel, noLabel, toneWhenTrue) {
    var tone = toneWhenTrue || "badge-success";
    return value
      ? '<span class="badge ' + tone + '">' + ui.icon("check") + esc(yesLabel || "Yes") + "</span>"
      : '<span class="badge badge-warn">' + ui.icon("x") + esc(noLabel || "No") + "</span>";
  }

  GT.registerView("settings", {
    title: "Settings",
    subtitle: "AI provider status, safety guardrails and storage — read directly from the running server",
    render: async function (host) {
      host.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Reading configuration…</span></div>';

      var state = { settings: null, health: null, test: null, testing: false, refreshing: false };

      try {
        var results = await Promise.all([
          api.get("/api/settings"),
          api.get("/api/health").catch(function (err) { return { __error: err }; }),
        ]);
        if (!host.isConnected) return;
        state.settings = results[0];
        state.health = results[1] && !results[1].__error ? results[1] : null;
        state.healthError = results[1] && results[1].__error ? results[1].__error.message : null;
      } catch (err) {
        if (!host.isConnected) return;
        host.innerHTML = ui.errorBanner(err) +
          '<div><button type="button" class="btn btn-secondary" data-retry>' + ui.icon("refresh") + "Try again</button></div>";
        var retry = host.querySelector("[data-retry]");
        if (retry) retry.addEventListener("click", GT.reload);
        return;
      }

      function render() {
        var s = state.settings;
        var ai = s.ai || {};
        var health = state.health;
        var safety = s.safety || {};
        var db = s.database || {};
        var uploads = s.uploads || {};

        /* ---------------- AI card ---------------- */
        var aiBanner = ai.configured
          ? '<div class="banner banner-success" role="status">' + ui.icon("checkCircle") +
              '<div class="banner-body"><div class="banner-title">AI provider connected</div>' +
              '<div class="banner-text">' + esc(ai.message || "AI features are enabled.") +
              " The agent, AI email replies and document summaries can now use <b>" + esc(ai.provider_label || ai.provider) + "</b> (" + esc(ai.model) + ").</div></div></div>"
          : '<div class="banner banner-warn" role="status">' + ui.icon("key") +
              '<div class="banner-body"><div class="banner-title">AI provider not configured</div>' +
              '<div class="banner-text">' + esc(ai.message || "Add AI_API_KEY to .env and restart the server.") + "</div>" +
              (ai.issue ? '<div class="banner-text" style="margin-top:4px">' + esc(ai.issue) + "</div>" : "") +
            "</div></div>";

        var missingHtml = (ai.missing && ai.missing.length)
          ? '<div class="tool-chips" style="margin-top:8px">' + ai.missing.map(function (m) { return '<span class="chip danger">' + esc(m) + "</span>"; }).join("") + "</div>"
          : "";

        var providerCards = (ai.supported_providers || []).map(function (p) {
          var active = p.id === ai.provider;
          return '<div class="provider-card' + (active ? " active" : "") + '"><b>' + esc(p.label) + (active ? " · current" : "") + "</b><span title=\"" + esc(p.default_model) + "\">" + esc(p.id) + " → " + esc(p.default_model) + "</span></div>";
        }).join("");

        var testHtml = "";
        if (state.test) {
          if (state.test.ok) {
            var t = state.test.data;
            testHtml =
              '<div class="banner banner-success test-result" role="status">' + ui.icon("checkCircle") +
                '<div class="banner-body"><div class="banner-title">Connection test passed in ' + esc(ui.fmtDuration(t.latency_ms)) + "</div>" +
                '<div class="banner-text">Provider replied “' + esc(t.reply || "OK") + "” using <b>" + esc(t.provider) + "</b> · model <code>" + esc(t.model) + "</code>.</div></div></div>";
          } else {
            testHtml =
              '<div class="banner banner-danger test-result" role="alert">' + ui.icon(state.test.error.code === "ai_not_configured" ? "key" : "alertTriangle") +
                '<div class="banner-body"><div class="banner-title">Connection test failed</div>' +
                '<div class="banner-text">' + esc(state.test.error.message) + "</div></div></div>";
          }
        }

        var setupSteps =
          '<ol class="steps">' +
            "<li>Make sure a <code>.env</code> file exists in the project root (copy <code>.env.example</code> if it does not).</li>" +
            "<li>Set <code>AI_API_KEY</code> to your provider key and choose <code>AI_PROVIDER</code> (defaults to <code>deepseek</code>).</li>" +
            "<li>Optionally set <code>AI_MODEL</code>, or <code>AI_BASE_URL</code> + <code>AI_MODEL</code> with <code>AI_PROVIDER=custom</code> for any OpenAI-compatible endpoint.</li>" +
            "<li>Restart the server (<code>python run.py</code>) and reload this page — the status above turns green.</li>" +
          "</ol>" +
          '<pre class="code-block" style="margin-top:12px"><span class="cm"># .env — backend only, never committed to git</span>\nAI_PROVIDER=deepseek\nAI_API_KEY=your-key-here\n<span class="cm"># optional overrides</span>\n<span class="cm"># AI_MODEL=deepseek-chat</span>\n<span class="cm"># AI_BASE_URL=https://api.deepseek.com/v1</span></pre>' +
          '<p class="hint" style="margin-top:10px">' + ui.icon("lock") + " The API key is read only by the backend from <code>.env</code>. It is never sent to the browser, stored in the database or included in any API response.</p>";

        /* ---------------- Safety card ---------------- */
        var toolChips = (safety.tools || []).map(function (t) {
          var destructive = (safety.destructive_tools || []).indexOf(t) !== -1;
          return '<span class="chip' + (destructive ? " danger" : "") + '" title="' + esc(t) + '">' + (destructive ? ui.icon("alertTriangle") : "") + esc(ui.toolLabel(t)) + (destructive ? " · needs confirmation" : "") + "</span>";
        }).join("");

        /* ---------------- Storage card ---------------- */
        var healthBadge = health
          ? (health.status === "ok"
              ? '<span class="badge badge-success">' + ui.icon("checkCircle") + "Healthy</span>"
              : '<span class="badge badge-danger">' + ui.icon("alertCircle") + esc(health.status) + "</span>")
          : '<span class="badge badge-danger">' + ui.icon("alertCircle") + esc(state.healthError || "Unreachable") + "</span>";

        host.innerHTML =
          '<div class="settings-grid">' +
            /* --- AI provider --- */
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("sparkles") + "AI provider</div>" +
                '<div class="card-sub">OpenAI-compatible chat completions with native function calling</div></div>' +
                '<div class="row-wrap">' +
                  '<button type="button" class="btn btn-secondary btn-sm" id="refreshSettingsBtn"' + (state.refreshing ? " disabled" : "") + ">" + (state.refreshing ? '<span class="spinner"></span>Refreshing…' : ui.icon("refresh") + "Refresh") + "</button>" +
                  '<button type="button" class="btn btn-primary btn-sm" id="testAiBtn"' + (state.testing ? " disabled" : "") + ">" + (state.testing ? '<span class="spinner"></span>Testing…' : ui.icon("play") + "Test connection") + "</button>" +
                "</div>" +
              "</div>" +
              '<div class="card-body stack">' +
                aiBanner +
                missingHtml +
                '<dl class="info-list">' +
                  infoRow("Provider", esc(ai.provider_label || ai.provider || "—") + ' <span class="dim mono" style="font-size:11.5px">(' + esc(ai.provider || "—") + ")</span>") +
                  infoRow("Model", '<span class="mono" style="font-size:12.5px">' + esc(ai.model || "—") + "</span>") +
                  infoRow("Base URL", '<span class="mono" style="font-size:12px">' + esc(ai.base_url || "—") + "</span>") +
                  infoRow("API key present", boolBadge(!!ai.has_api_key, "Yes · stored in .env", "No", "badge-success")) +
                  infoRow("Key required", ai.requires_key ? "Yes" : "No (custom endpoint)") +
                  infoRow("Status", ai.configured
                    ? '<span class="badge badge-success"><span class="dot"></span>Configured</span>'
                    : '<span class="badge badge-warn"><span class="dot"></span>Not configured</span>') +
                "</dl>" +
                testHtml +
                '<div><div class="doc-section-title">' + ui.icon("server") + "Supported providers</div>" +
                  '<div class="provider-grid">' + providerCards + "</div></div>" +
              "</div>" +
            "</section>" +

            /* --- Setup guide --- */
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("key") + "Connecting your AI key</div>" +
                '<div class="card-sub">Everything else works without a key — the agent and AI generation light up once it is set</div></div></div>' +
              '<div class="card-body stack">' +
                setupSteps +
                '<div class="note-strip">' + ui.icon("info") +
                  "<span><b>No key yet?</b> DeepSeek keys are created at <a class=\"link\" href=\"https://platform.deepseek.com/api_keys\" target=\"_blank\" rel=\"noopener noreferrer\">platform.deepseek.com/api_keys</a>. Any OpenAI-compatible provider works too — pick it with <code>AI_PROVIDER</code>.</span>" +
                "</div>" +
                '<div class="note-strip">' + ui.icon("zap") +
                  "<span><b>Works right now without AI:</b> CRM leads, tasks, dashboard, activity history, rule-based email analysis, manual email drafts, document upload with text/key-date/key-amount extraction.</span>" +
                "</div>" +
              "</div>" +
            "</section>" +

            /* --- Safety --- */
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("shieldCheck") + "Safety & guardrails</div>" +
                '<div class="card-sub">How the agent is constrained on this server</div></div></div>' +
              '<div class="card-body stack">' +
                '<dl class="info-list">' +
                  infoRow("Allowlisted tools only", '<span class="badge badge-success">' + ui.icon("check") + esc((safety.tools || []).length) + " tools</span>") +
                  infoRow("Confirmation before deletes", boolBadge(!!safety.confirmation_required, "Required", "Off", "badge-success")) +
                  infoRow("Arbitrary code / shell execution", boolBadge(!safety.arbitrary_code_execution, "Disabled", "Enabled", "badge-success")) +
                  infoRow("Unknown tool calls", '<span class="badge badge-neutral">Rejected</span>') +
                  infoRow("Tool arguments", '<span class="badge badge-neutral">Validated server-side</span>') +
                "</dl>" +
                '<div><div class="doc-section-title">' + ui.icon("zap") + "Agent tools</div>" +
                  '<div class="tool-chips">' + toolChips + "</div></div>" +
                '<div><div class="doc-section-title" style="margin-top:4px">' + ui.icon("alertTriangle") + "Destructive tools (never run without your confirmation)</div>" +
                  '<div class="tool-chips">' +
                    (safety.destructive_tools || []).map(function (t) {
                      return '<span class="chip danger">' + esc(ui.toolLabel(t)) + ' <span class="mono" style="font-size:11px">' + esc(t) + "</span></span>";
                    }).join("") +
                  "</div></div>" +
              "</div>" +
            "</section>" +

            /* --- Storage & status --- */
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("database") + "Storage & server status</div>" +
                '<div class="card-sub">Local, persistent and file-based — no external services</div></div></div>' +
              '<div class="card-body stack">' +
                '<dl class="info-list">' +
                  infoRow("Application", esc((s.app && s.app.name) || "GT Automate AI") + ' <span class="dim">v' + esc((s.app && s.app.version) || "—") + "</span>") +
                  infoRow("Server health", healthBadge) +
                  infoRow("Database", esc(db.engine || "sqlite") + " · " + (db.persistent ? "persistent" : "non-persistent")) +
                  infoRow("Database location", '<span class="mono" style="font-size:12px">' + esc(db.location || "—") + "</span>") +
                  infoRow("Uploads folder", '<span class="mono" style="font-size:12px">' + esc(uploads.folder || "—") + "</span>") +
                  infoRow("Max upload size", esc(uploads.max_file_mb) + " MB") +
                "</dl>" +
                (health
                  ? '<p class="hint">' + ui.icon("clock") + " Last health check: database " + esc(health.database) + " · AI " + (health.ai ? "configured" : "not configured") + ". Data lives in SQLite, so leads, tasks, drafts, documents and activity survive a server restart.</p>"
                  : "") +
                '<div class="note-strip">' + ui.icon("info") +
                  "<span>Settings shown here are read from the running backend and are changed in <code>.env</code> or the database — this page never pretends to save values that would not persist.</span>" +
                "</div>" +
              "</div>" +
            "</section>" +
          "</div>";

        /* ---------------- events ---------------- */
        var testBtn = host.querySelector("#testAiBtn");
        if (testBtn) testBtn.addEventListener("click", runAiTest);
        var refreshBtn = host.querySelector("#refreshSettingsBtn");
        if (refreshBtn) refreshBtn.addEventListener("click", refreshAll);
      }

      async function runAiTest() {
        if (state.testing) return;
        state.testing = true;
        state.test = null;
        render();
        try {
          var data = await api.post("/api/ai/test");
          state.test = { ok: true, data: data };
        } catch (err) {
          state.test = { ok: false, error: { code: err.code, message: err.message } };
        }
        state.testing = false;
        if (!host.isConnected) return;
        render();
        if (state.test.ok) {
          ui.toast("AI connection test passed.", "success");
          GT.refreshAiStatus();
        } else {
          ui.toast(state.test.error.message, "error");
        }
      }

      async function refreshAll() {
        if (state.refreshing) return;
        state.refreshing = true;
        render();
        try {
          var results = await Promise.all([
            api.get("/api/settings"),
            api.get("/api/health").catch(function (err) { return { __error: err }; }),
          ]);
          state.settings = results[0];
          if (results[1] && !results[1].__error) {
            state.health = results[1];
            state.healthError = null;
          } else {
            state.health = null;
            state.healthError = results[1] && results[1].__error ? results[1].__error.message : "Unreachable";
          }
          GT.refreshAiStatus();
          ui.toast("Configuration refreshed.", "success");
        } catch (err) {
          ui.toast(err.message, "error");
        }
        state.refreshing = false;
        if (host.isConnected) render();
      }

      render();
    },
  });
})();
