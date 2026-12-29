/* ==========================================================================
   View: Activity History — every agent instruction and tool execution.
   Endpoint: GET /api/activities?kind=&status=&tool=&limit=
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  var KINDS = [
    { key: "", label: "All events" },
    { key: "instruction", label: "Instructions" },
    { key: "tool", label: "Tool executions" },
  ];
  var STATUSES = ["success", "error", "pending_confirmation", "cancelled", "in_progress"];
  var LIMITS = [25, 50, 100, 200];
  var FALLBACK_TOOLS = [
    "analyze_email", "create_lead", "create_task", "delete_lead", "delete_task", "generate_email_reply",
    "get_dashboard_stats", "list_email_drafts", "list_leads", "list_tasks", "summarize_document",
    "update_lead", "update_lead_status", "update_task",
  ];

  function kindTitle(a) {
    if (a.kind === "instruction") return a.instruction || "Instruction";
    return ui.toolLabel(a.tool_name);
  }

  function rowHtml(a) {
    var isTool = a.kind === "tool";
    var iconName = isTool ? "zap" : "messageSquare";
    var iconClass = "activity-icon " + (isTool ? "st-" + esc(a.status) : "kind-instruction");
    var statusText = ui.statusLabel(a.status);

    var html =
      '<div class="activity-row">' +
        '<div class="' + iconClass + '">' + ui.icon(iconName) + "</div>" +
        '<div class="activity-main">' +
          '<div class="activity-title">' + esc(kindTitle(a)) + "</div>" +
          (isTool
            ? '<div class="activity-sub"><span class="mono" style="font-size:11.5px;color:var(--text-3)">' + esc(a.tool_name || "tool") + "</span>" +
              (a.result_summary ? " · " + esc(a.result_summary) : "") + "</div>"
            : (a.result_summary ? '<div class="activity-sub">' + esc(a.result_summary) + "</div>" : "")) +
          (a.error_message ? '<div class="activity-error">' + ui.icon("alertCircle") + " " + esc(a.error_message) + "</div>" : "") +
          (a.arguments
            ? '<details class="activity-args"><summary>' + ui.icon("list") + " Arguments</summary><pre>" + esc(ui.safeJson(a.arguments)) + "</pre></details>"
            : "") +
        "</div>" +
        '<div class="activity-side">' +
          '<span class="badge ' + ui.statusBadgeClass(a.status) + '">' + ui.icon(ui.statusIcon(a.status)) + esc(statusText) + "</span>" +
          (isTool && a.duration_ms !== null && a.duration_ms !== undefined ? "<span>" + esc(ui.fmtDuration(a.duration_ms)) + "</span>" : "") +
          '<span title="' + esc(ui.fmtDateTime(a.created_at)) + '">' + esc(ui.timeAgo(a.created_at)) + "</span>" +
          (a.conversation_id
            ? '<a class="link" href="#/assistant/' + esc(a.conversation_id) + '" title="Open the conversation this came from">' + ui.icon("messageSquare") + " Conversation #" + esc(a.conversation_id) + "</a>"
            : "") +
        "</div>" +
      "</div>";
    return html;
  }

  GT.registerView("activity", {
    title: "Activity History",
    subtitle: "The full audit trail of agent instructions, tool executions, errors and confirmations",
    render: async function (host) {
      var state = {
        kind: "",
        status: "",
        tool: "",
        limit: 50,
        activities: [],
        seq: 0,
        loaded: false,
        tools: FALLBACK_TOOLS.slice(),
      };

      host.innerHTML =
        '<div class="toolbar">' +
          '<div class="tabs" id="actKindTabs" role="tablist" aria-label="Filter activity by kind"></div>' +
          '<div class="spacer"></div>' +
          '<label class="sr-only" for="actStatus">Filter by status</label>' +
          '<select class="select select-sm" id="actStatus" style="width:auto;min-width:150px">' +
            '<option value="">All statuses</option>' +
            STATUSES.map(function (s) { return '<option value="' + esc(s) + '">' + esc(ui.statusLabel(s)) + "</option>"; }).join("") +
          "</select>" +
          '<label class="sr-only" for="actTool">Filter by tool</label>' +
          '<select class="select select-sm" id="actTool" style="width:auto;min-width:170px"><option value="">All tools</option></select>' +
          '<label class="sr-only" for="actLimit">Rows to show</label>' +
          '<select class="select select-sm" id="actLimit" style="width:auto;min-width:110px">' +
            LIMITS.map(function (n) { return '<option value="' + n + '"' + (n === 50 ? " selected" : "") + ">Last " + n + "</option>"; }).join("") +
          "</select>" +
        "</div>" +
        '<div id="activityBody"></div>';

      var kindTabs = host.querySelector("#actKindTabs");
      var statusSelect = host.querySelector("#actStatus");
      var toolSelect = host.querySelector("#actTool");
      var limitSelect = host.querySelector("#actLimit");
      var bodyEl = host.querySelector("#activityBody");

      function renderKindTabs() {
        kindTabs.innerHTML = KINDS.map(function (k) {
          var active = state.kind === k.key;
          return '<button type="button" class="tab' + (active ? " active" : "") + '" role="tab" aria-selected="' + active + '" data-kind="' + esc(k.key) + '">' + esc(k.label) + "</button>";
        }).join("");
        kindTabs.querySelectorAll("[data-kind]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var key = btn.getAttribute("data-kind");
            if (key === state.kind) return;
            state.kind = key;
            renderKindTabs();
            refresh();
          });
        });
      }

      function fillToolOptions() {
        var current = state.tool;
        toolSelect.innerHTML = '<option value="">All tools</option>' + state.tools.map(function (t) {
          return '<option value="' + esc(t) + '">' + esc(ui.toolLabel(t)) + " · " + esc(t) + "</option>";
        }).join("");
        toolSelect.value = current;
        if (toolSelect.value !== current) toolSelect.value = "";
      }

      async function loadTools() {
        try {
          var data = await api.get("/api/settings");
          var tools = (data.safety && data.safety.tools) || [];
          var merged = tools.concat(["generate_email_reply", "summarize_document"]).filter(function (t, i, arr) {
            return arr.indexOf(t) === i;
          }).sort();
          if (merged.length) state.tools = merged;
          fillToolOptions();
        } catch (err) {
          fillToolOptions();
        }
      }

      function renderRows() {
        if (!state.activities.length) {
          var filtered = state.kind || state.status || state.tool;
          bodyEl.innerHTML = '<div class="card"><div class="card-body">' + (filtered
            ? ui.emptyState({
                icon: "filter",
                title: "No activity matches these filters",
                text: "Try a wider time window, a different status or clear the tool filter.",
                actions: '<button type="button" class="btn btn-secondary" id="clearActFilters">' + ui.icon("x") + "Clear filters</button>",
              })
            : ui.emptyState({
                icon: "activity",
                title: "No activity recorded yet",
                text: "Every instruction you give the AI Assistant and every tool it runs — from the assistant, the Email Assistant or Documents — is recorded here with its arguments, result, status and duration.",
                actions: '<a class="btn btn-primary" href="#/assistant">' + ui.icon("sparkles") + "Open AI Assistant</a>",
              })) + "</div></div>";
          var clearBtn = bodyEl.querySelector("#clearActFilters");
          if (clearBtn) clearBtn.addEventListener("click", function () {
            state.kind = "";
            state.status = "";
            state.tool = "";
            statusSelect.value = "";
            toolSelect.value = "";
            renderKindTabs();
            refresh();
          });
          return;
        }

        bodyEl.innerHTML =
          '<div class="card"><div class="activity-list">' + state.activities.map(rowHtml).join("") + "</div>" +
          '<div class="card-foot">Showing ' + state.activities.length + " record" + (state.activities.length === 1 ? "" : "s") +
            " · newest first · limit " + state.limit + "</div></div>";
      }

      async function refresh() {
        var seq = ++state.seq;
        if (!state.loaded) {
          bodyEl.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading activity…</span></div>';
        }
        var query = { limit: state.limit };
        if (state.kind) query.kind = state.kind;
        if (state.status) query.status = state.status;
        if (state.tool) query.tool = state.tool;
        try {
          var data = await api.get("/api/activities", query);
          if (seq !== state.seq || !host.isConnected) return;
          state.loaded = true;
          state.activities = data.activities || [];
          renderRows();
        } catch (err) {
          if (seq !== state.seq || !host.isConnected) return;
          bodyEl.innerHTML = ui.errorBanner(err) +
            '<div style="margin-top:12px"><button type="button" class="btn btn-secondary" id="retryActivity">' + ui.icon("refresh") + "Try again</button></div>";
          var retry = bodyEl.querySelector("#retryActivity");
          if (retry) retry.addEventListener("click", refresh);
        }
      }

      statusSelect.addEventListener("change", function () { state.status = statusSelect.value; refresh(); });
      toolSelect.addEventListener("change", function () { state.tool = toolSelect.value; refresh(); });
      limitSelect.addEventListener("change", function () { state.limit = Number(limitSelect.value) || 50; refresh(); });

      renderKindTabs();
      fillToolOptions();
      await Promise.all([loadTools(), refresh()]);
    },
  });
})();
