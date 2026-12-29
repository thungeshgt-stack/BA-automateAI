/* ==========================================================================
   View: Overview — live business + AI activity snapshot (GET /api/dashboard)
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;

  var PIPELINE_COLORS = {
    New: "linear-gradient(90deg, #3b82f6, #60a5fa)",
    Contacted: "linear-gradient(90deg, #f59e0b, #fbbf24)",
    Qualified: "linear-gradient(90deg, #8b5cf6, #a78bfa)",
    Converted: "linear-gradient(90deg, #10b981, #34d399)",
  };
  var PIPELINE_DOTS = { New: "#60a5fa", Contacted: "#fbbf24", Qualified: "#a78bfa", Converted: "#34d399" };
  var PRIORITY_COLORS = {
    Low: "linear-gradient(90deg, #64748b, #94a3b8)",
    Medium: "linear-gradient(90deg, #f59e0b, #fbbf24)",
    High: "linear-gradient(90deg, #ef4444, #fb7185)",
  };
  var TASK_STATUS_BADGE = { Pending: "badge-info", "In Progress": "badge-warn", Completed: "badge-success" };

  function esc(v) { return ui.esc(v); }

  function actionLink(hash, label, iconName) {
    return '<a class="link" href="' + hash + '">' + (iconName ? ui.icon(iconName) + " " : "") + esc(label) + "</a>";
  }

  function miniEmpty(text, actionHtml) {
    return '<div class="cta-empty"><p class="dim" style="font-size:12.5px">' + esc(text) + "</p>" + (actionHtml || "") + "</div>";
  }

  function pipelineHtml(data) {
    if (!data.stats.leads.total) {
      return '<div class="cta-empty"><p class="dim" style="font-size:13px">No leads in the pipeline yet.</p>' +
        actionLink("#/leads", "Add your first lead", "plus") + "</div>";
    }
    return '<div class="pipeline">' + data.pipeline.map(function (p) {
      var width = Math.max(0, Math.min(100, Number(p.percent) || 0));
      return (
        '<div class="pipeline-row">' +
          '<span class="pipeline-name"><span class="mini-dot" style="background:' + (PIPELINE_DOTS[p.status] || "#94a3b8") + '"></span>' + esc(p.status) + "</span>" +
          '<div class="bar-track" role="img" aria-label="' + esc(p.status + ": " + p.count + " leads (" + p.percent + "%)") + '">' +
            '<div class="bar-fill" style="width:' + (p.count ? Math.max(width, 2) : 0) + "%;--bar:" + (PIPELINE_COLORS[p.status] || "var(--gradient)") + '"></div>' +
          "</div>" +
          '<span class="pipeline-val"><b>' + esc(p.count) + "</b> · " + esc(p.percent) + "%</span>" +
        "</div>"
      );
    }).join("") + "</div>";
  }

  function priorityHtml(data) {
    var rows = data.task_priorities || [];
    var total = rows.reduce(function (sum, r) { return sum + r.count; }, 0);
    if (!total) {
      return '<div class="cta-empty"><p class="dim" style="font-size:13px">No tasks yet. Create one from the Tasks page or ask the assistant.</p>' +
        actionLink("#/tasks", "Add a task", "plus") + "</div>";
    }
    var max = Math.max.apply(null, rows.map(function (r) { return r.count; }).concat([1]));
    return '<div class="pipeline">' + rows.map(function (r) {
      var width = Math.round((r.count / max) * 100);
      return (
        '<div class="pipeline-row">' +
          '<span class="pipeline-name">' + esc(r.priority) + "</span>" +
          '<div class="bar-track" role="img" aria-label="' + esc(r.priority + " priority: " + r.count + " tasks") + '">' +
            '<div class="bar-fill" style="width:' + (r.count ? Math.max(width, 4) : 0) + "%;--bar:" + (PRIORITY_COLORS[r.priority] || "var(--gradient)") + '"></div>' +
          "</div>" +
          '<span class="pipeline-val"><b>' + esc(r.count) + "</b></span>" +
        "</div>"
      );
    }).join("") + "</div>";
  }

  function recentLeadsHtml(data) {
    if (!data.recent_leads.length) {
      return miniEmpty("No leads yet. Add one here or tell the assistant: “Add a lead named …”.",
        '<button type="button" class="btn btn-secondary btn-sm" data-go="new-lead">' + ui.icon("plus") + "New lead</button>");
    }
    return '<div class="mini-list">' + data.recent_leads.map(function (lead) {
      return (
        '<div class="mini-item">' +
          '<div class="mini-avatar">' + esc(ui.initials(lead.name)) + "</div>" +
          '<div class="mini-main">' +
            '<div class="mini-title">' + esc(lead.name) + "</div>" +
            '<div class="mini-sub">' + esc(lead.company || lead.email || "No company or email") + "</div>" +
          "</div>" +
          '<div class="mini-side">' + ui.leadStatusBadge(lead.status) +
            '<span title="' + esc(ui.fmtDateTime(lead.created_at)) + '">' + esc(ui.timeAgo(lead.created_at)) + "</span>" +
          "</div>" +
        "</div>"
      );
    }).join("") + "</div>";
  }

  function upcomingTasksHtml(data) {
    if (!data.upcoming_tasks.length) {
      return miniEmpty("No open tasks. Create one here or ask the assistant to set a reminder.",
        '<button type="button" class="btn btn-secondary btn-sm" data-go="new-task">' + ui.icon("plus") + "New task</button>");
    }
    return '<div class="mini-list">' + data.upcoming_tasks.map(function (task) {
      var dueLabel = task.due_date ? ui.fmtDueDate(task.due_date) : "No due date";
      var dueHtml = task.due_date
        ? '<span class="' + (task.is_overdue ? "due-overdue" : "") + '" title="Due ' + esc(task.due_date) + '">' + ui.icon("calendar") + " " + esc(dueLabel) + "</span>"
        : '<span class="dim">' + ui.icon("calendar") + " " + esc(dueLabel) + "</span>";
      return (
        '<div class="mini-item">' +
          '<div class="mini-avatar ' + (task.is_overdue ? "danger" : task.priority === "High" ? "warn" : "") + '">' + ui.icon("checkSquare") + "</div>" +
          '<div class="mini-main">' +
            '<div class="mini-title">' + esc(task.title) + "</div>" +
            '<div class="mini-sub" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">' + ui.priorityBadge(task.priority) + dueHtml + "</div>" +
          "</div>" +
          '<div class="mini-side"><span class="badge ' + (TASK_STATUS_BADGE[task.status] || "badge-neutral") + '">' + esc(task.status) + "</span></div>" +
        "</div>"
      );
    }).join("") + "</div>";
  }

  function instructionHtml(a) {
    var open = a.conversation_id
      ? '<a href="#/assistant/' + esc(a.conversation_id) + '" class="mini-item mini-link">'
      : '<div class="mini-item">';
    var close = a.conversation_id ? "</a>" : "</div>";
    return (
      open +
        '<div class="mini-avatar"><span data-kind-icon>' + ui.icon("messageSquare") + "</span></div>" +
        '<div class="mini-main">' +
          '<div class="mini-title">' + esc(ui.truncate(a.instruction || "Instruction", 110)) + "</div>" +
          '<div class="mini-sub">' + esc(ui.statusLabel(a.status)) + " · " + esc(ui.timeAgo(a.created_at)) + "</div>" +
        "</div>" +
        '<div class="mini-side"><span class="badge ' + ui.statusBadgeClass(a.status) + '">' + ui.icon(ui.statusIcon(a.status)) + esc(ui.statusLabel(a.status)) + "</span></div>" +
      close
    );
  }

  function toolHtml(a) {
    return (
      '<div class="mini-item">' +
        '<div class="mini-avatar ' + (a.status === "error" ? "danger" : a.status === "pending_confirmation" ? "warn" : "info") + '">' + ui.icon("zap") + "</div>" +
        '<div class="mini-main">' +
          '<div class="mini-title">' + esc(ui.toolLabel(a.tool_name)) + "</div>" +
          '<div class="mini-sub">' + esc(ui.truncate(a.error_message || a.result_summary || "No summary", 110)) + " · " + esc(ui.timeAgo(a.created_at)) + "</div>" +
        "</div>" +
        '<div class="mini-side"><span class="badge ' + ui.statusBadgeClass(a.status) + '">' + ui.icon(ui.statusIcon(a.status)) + esc(ui.statusLabel(a.status)) + "</span></div>" +
      "</div>"
    );
  }

  function renderDashboard(host, data) {
    var stats = data.stats;
    var ai = data.ai || {};
    var leads = stats.leads;
    var tasks = stats.tasks;
    var drafts = stats.email_drafts;
    var activity = stats.activity;
    var openTasks = tasks.pending + tasks.in_progress;
    var totalActions = activity.instructions + activity.tool_executions;

    var html = "";

    if (!ai.configured) {
      html +=
        '<div class="banner banner-warn" role="status">' +
          ui.icon("key") +
          '<div class="banner-body">' +
            '<div class="banner-title">AI provider not connected — agent and AI replies are switched off</div>' +
            '<div class="banner-text">' + esc(ai.message || "Set AI_API_KEY in .env and restart the server.") + "</div>" +
            '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>" +
          "</div>" +
        "</div>";
    }

    html +=
      '<section class="hero-card">' +
        '<div class="hero-copy">' +
          '<div class="hero-eyebrow">' + ui.icon("sparkles") + "GT Automate AI · Live workspace</div>" +
          "<h2>Run your business with one controlled AI agent</h2>" +
          "<p>Ask in plain English and the agent uses validated backend tools to manage leads, tasks, email replies and documents. Every action is confirmed where needed and recorded in Activity History.</p>" +
          '<div class="hero-actions" style="margin-top:16px">' +
            '<a class="btn btn-primary" href="#/assistant">' + ui.icon("sparkles") + "Open AI Assistant</a>" +
            '<button type="button" class="btn btn-secondary" data-ask-ai>' + ui.icon("wand") + "Ask the agent to add a lead</button>" +
          "</div>" +
        "</div>" +
      "</section>";

    html +=
      '<section class="stat-grid" aria-label="Key statistics">' +
        '<article class="stat-card" style="--glow:rgba(109,124,255,.28)">' +
          '<div class="stat-top"><div class="stat-icon">' + ui.icon("users") + '</div><span class="stat-label">Total leads</span></div>' +
          '<div class="stat-value">' + esc(leads.total) + "</div>" +
          '<div class="stat-breakdown">' +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#60a5fa"></span>New</span><b>' + esc(leads.new) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#fbbf24"></span>Contacted</span><b>' + esc(leads.contacted) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#a78bfa"></span>Qualified</span><b>' + esc(leads.qualified) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#34d399"></span>Converted</span><b>' + esc(leads.converted) + "</b></div>" +
          "</div>" +
        "</article>" +
        '<article class="stat-card" style="--glow:rgba(52,211,153,.22)">' +
          '<div class="stat-top"><div class="stat-icon" style="--icon-bg:rgba(52,211,153,.12);--icon-fg:#6ee7b7;--icon-bd:rgba(52,211,153,.26)">' + ui.icon("checkSquare") + '</div><span class="stat-label">Open tasks</span></div>' +
          '<div class="stat-value">' + esc(openTasks) + "</div>" +
          '<div class="stat-breakdown">' +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#60a5fa"></span>Pending</span><b>' + esc(tasks.pending) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#fbbf24"></span>In progress</span><b>' + esc(tasks.in_progress) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#34d399"></span>Completed</span><b>' + esc(tasks.completed) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#94a3b8"></span>Total</span><b>' + esc(tasks.total) + "</b></div>" +
          "</div>" +
          '<div class="stat-sub">' +
            (tasks.overdue ? '<span class="badge badge-danger">' + ui.icon("clock") + esc(tasks.overdue) + " overdue</span>" : "") +
            '<span class="badge badge-neutral">High priority: ' + esc(tasks.high_priority) + "</span>" +
          "</div>" +
        "</article>" +
        '<article class="stat-card" style="--glow:rgba(34,211,238,.22)">' +
          '<div class="stat-top"><div class="stat-icon" style="--icon-bg:rgba(34,211,238,.12);--icon-fg:#67e8f9;--icon-bd:rgba(34,211,238,.26)">' + ui.icon("mail") + '</div><span class="stat-label">Email drafts</span></div>' +
          '<div class="stat-value">' + esc(drafts.total) + "</div>" +
          '<div class="stat-breakdown">' +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#a78bfa"></span>AI-generated</span><b>' + esc(drafts.ai_generated) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#94a3b8"></span>Manual</span><b>' + esc(drafts.manual) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#60a5fa"></span>Documents stored</span><b>' + esc(stats.documents.total) + "</b></div>" +
          "</div>" +
          '<div class="stat-sub">Drafts are saved locally — nothing is sent by email.</div>' +
        "</article>" +
        '<article class="stat-card" style="--glow:rgba(167,139,250,.26)">' +
          '<div class="stat-top"><div class="stat-icon" style="--icon-bg:rgba(167,139,250,.14);--icon-fg:#c4b5fd;--icon-bd:rgba(167,139,250,.28)">' + ui.icon("zap") + '</div><span class="stat-label">Agent actions</span></div>' +
          '<div class="stat-value">' + esc(totalActions) + "</div>" +
          '<div class="stat-breakdown">' +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#a5b0ff"></span>Instructions</span><b>' + esc(activity.instructions) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#67e8f9"></span>Tool executions</span><b>' + esc(activity.tool_executions) + "</b></div>" +
            '<div class="stat-break-row"><span><span class="mini-dot" style="background:#f87171"></span>Errors</span><b>' + esc(activity.errors) + "</b></div>" +
          "</div>" +
          '<div class="stat-sub">' +
            (activity.pending_confirmations
              ? '<span class="badge badge-warn">' + ui.icon("alertTriangle") + esc(activity.pending_confirmations) + " awaiting confirmation</span>"
              : '<span class="badge badge-neutral">No pending confirmations</span>') +
          "</div>" +
        "</article>" +
      "</section>";

    html +=
      '<section class="card">' +
        '<div class="card-head"><div><div class="card-title">' + ui.icon("zap", "") + "Quick actions</div>" +
        '<div class="card-sub">Shortcuts that open the real module or pre-fill the agent</div></div></div>' +
        '<div class="card-body"><div class="quick-grid">' +
          '<button type="button" class="quick-btn" data-go="new-lead"><span class="stat-icon">' + ui.icon("users") + "</span>New lead</button>" +
          '<button type="button" class="quick-btn" data-go="new-task"><span class="stat-icon" style="--icon-bg:rgba(52,211,153,.12);--icon-fg:#6ee7b7;--icon-bd:rgba(52,211,153,.26)">' + ui.icon("checkSquare") + "</span>New task</button>" +
          '<a class="quick-btn" href="#/email"><span class="stat-icon" style="--icon-bg:rgba(34,211,238,.12);--icon-fg:#67e8f9;--icon-bd:rgba(34,211,238,.26)">' + ui.icon("mail") + "</span>Draft an email reply</a>" +
          '<a class="quick-btn" href="#/documents"><span class="stat-icon" style="--icon-bg:rgba(251,191,36,.12);--icon-fg:#fcd34d;--icon-bd:rgba(251,191,36,.26)">' + ui.icon("fileText") + "</span>Upload a document</a>" +
        "</div></div>" +
      "</section>";

    html +=
      '<section class="grid grid-main">' +
        '<article class="card">' +
          '<div class="card-head"><div><div class="card-title">' + ui.icon("trendingUp") + "Sales pipeline</div>" +
            '<div class="card-sub">Lead distribution by CRM status (' + esc(leads.total) + " total)</div></div>" +
            actionLink("#/leads", "Open CRM", "arrowRight") + "</div>" +
          '<div class="card-body">' + pipelineHtml(data) + "</div>" +
        "</article>" +
        '<article class="card">' +
          '<div class="card-head"><div><div class="card-title">' + ui.icon("chart") + "Task priorities</div>" +
            '<div class="card-sub">Every task by priority (' + esc(tasks.total) + " total)</div></div>" +
            actionLink("#/tasks", "Open tasks", "arrowRight") + "</div>" +
          '<div class="card-body">' + priorityHtml(data) + "</div>" +
        "</article>" +
      "</section>";

    html +=
      '<section class="grid grid-main">' +
        '<article class="card">' +
          '<div class="card-head"><div><div class="card-title">' + ui.icon("users") + "Recent leads</div>" +
            '<div class="card-sub">Newest additions to your CRM</div></div>' +
            '<button type="button" class="btn btn-secondary btn-sm" data-go="new-lead">' + ui.icon("plus") + "New lead</button></div>" +
          '<div class="card-body">' + recentLeadsHtml(data) + "</div>" +
        "</article>" +
        '<article class="card">' +
          '<div class="card-head"><div><div class="card-title">' + ui.icon("checkSquare") + "Upcoming tasks</div>" +
            '<div class="card-sub">Open tasks, earliest deadline first</div></div>' +
            '<a class="link" href="#/tasks">View all ' + ui.icon("arrowRight") + "</a></div>" +
          '<div class="card-body">' + upcomingTasksHtml(data) + "</div>" +
        "</article>" +
      "</section>";

    html +=
      '<section class="card">' +
        '<div class="card-head"><div><div class="card-title">' + ui.icon("activity") + "Recent AI activity</div>" +
          '<div class="card-sub">Latest instructions sent to the agent and the tools it executed</div></div>' +
          '<a class="link" href="#/activity">View activity history ' + ui.icon("arrowRight") + "</a></div>" +
        '<div class="card-body"><div class="grid grid-2">' +
          "<div>" +
            '<div class="doc-section-title">' + ui.icon("messageSquare") + "Instructions</div>" +
            (data.recent_activities.length
              ? '<div class="mini-list">' + data.recent_activities.map(instructionHtml).join("") + "</div>"
              : miniEmpty("No instructions yet. Ask the agent something to see it here.", '<a class="link" href="#/assistant">Open AI Assistant ' + ui.icon("arrowRight") + "</a>")) +
          "</div>" +
          "<div>" +
            '<div class="doc-section-title">' + ui.icon("zap") + "Tool executions</div>" +
            (data.recent_tool_executions.length
              ? '<div class="mini-list">' + data.recent_tool_executions.map(toolHtml).join("") + "</div>"
              : miniEmpty("No tool executions recorded yet. CRM, tasks and email actions run through these tools.", '<a class="link" href="#/settings">See available tools ' + ui.icon("arrowRight") + "</a>")) +
          "</div>" +
        "</div></div>" +
        '<div class="card-foot">Live data from SQLite · updated ' + esc(ui.fmtDateTime(data.generated_at)) + " · " + esc(ui.timeAgo(data.generated_at)) + "</div>" +
      "</section>";

    host.innerHTML = html;

    host.querySelectorAll("[data-go]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var intent = btn.getAttribute("data-go");
        GT.requestIntent(intent);
        GT.navigate(intent === "new-lead" ? "#/leads" : "#/tasks");
      });
    });
    var askBtn = host.querySelector("[data-ask-ai]");
    if (askBtn) {
      askBtn.addEventListener("click", function () {
        GT.prefillPrompt("Add a new lead named Priya Nair from Nair Interiors who needs a website redesign.");
        GT.navigate("#/assistant");
      });
    }
  }

  GT.registerView("overview", {
    title: "Overview",
    subtitle: "Live snapshot of your leads, tasks, drafts and AI activity",
    render: async function (host) {
      host.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading live dashboard…</span></div>';
      var data;
      try {
        data = await api.get("/api/dashboard");
      } catch (err) {
        if (!host.isConnected) return;
        host.innerHTML = ui.errorBanner(err) +
          '<div><button type="button" class="btn btn-secondary" data-retry>' + ui.icon("refresh") + "Try again</button></div>";
        var retry = host.querySelector("[data-retry]");
        if (retry) retry.addEventListener("click", GT.reload);
        return;
      }
      if (!host.isConnected) return;
      renderDashboard(host, data);
    },
  });
})();
