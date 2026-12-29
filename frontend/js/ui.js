/* ==========================================================================
   GT Automate AI — shared UI helpers (icons, formatting, toasts, modals)
   ========================================================================== */
(function () {
  "use strict";

  var GT = (window.GT = window.GT || {});

  /* ---------------------------------------------------------------------- */
  /* Icons — inline SVG (Lucide-style strokes), no external icon font       */
  /* ---------------------------------------------------------------------- */
  var ICON_PATHS = {
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.7 1.8 1.8.7-1.8.7L19 20l-.7-1.8-1.8-.7 1.8-.7L19 15z"/><path d="M5 3l.6 1.4L7 5l-1.4.6L5 7l-.6-1.4L3 5l1.4-.6L5 3z"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    user: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    checkSquare: '<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    fileText: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><line x1="10" y1="9" x2="8" y2="9"/>',
    activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.9 4.9 7 7M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1"/>',
    menu: '<line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="20" y2="18"/>',
    refresh: '<path d="M20 12a8 8 0 1 1-2.34-5.66"/><polyline points="20 4 20 9 15 9"/>',
    plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    search: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    trash: '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    send: '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
    check: '<polyline points="20 6 9 17 4 12"/>',
    alertTriangle: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    alertCircle: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
    info: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    chevronDown: '<polyline points="6 9 12 15 18 9"/>',
    chevronRight: '<polyline points="9 18 15 12 9 6"/>',
    copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
    bot: '<rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/>',
    zap: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    arrowRight: '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/><path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3"/>',
    key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
    building: '<path d="M3 21h18"/><path d="M5 21V7l7-4 7 4v14"/><path d="M9 9h1M9 13h1M14 9h1M14 13h1"/><path d="M10 21v-4h4v4"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
    trendingUp: '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
    externalLink: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    checkCircle: '<circle cx="12" cy="12" r="10"/><polyline points="8 12 11 15 16 9"/>',
    xCircle: '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    rotateCcw: '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
    folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    server: '<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><line x1="6" y1="7" x2="6.01" y2="7"/><line x1="6" y1="17" x2="6.01" y2="17"/>',
    messageSquare: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    filter: '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>',
    shieldCheck: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    wand: '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8 19 13M17.8 6.2 19 5M3 21l9-9M12.2 6.2 11 5"/>',
  };

  function icon(name, extraClass) {
    var body = ICON_PATHS[name] || ICON_PATHS.info;
    return (
      '<svg class="icon' + (extraClass ? " " + extraClass : "") + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      body +
      "</svg>"
    );
  }

  function hydrateStaticIcons(root) {
    (root || document).querySelectorAll("[data-icon]").forEach(function (el) {
      el.innerHTML = icon(el.getAttribute("data-icon"));
    });
  }

  /* ---------------------------------------------------------------------- */
  /* Text / formatting                                                      */
  /* ---------------------------------------------------------------------- */

  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function parseDate(value) {
    if (!value) return null;
    var d = new Date(value);
    return isNaN(d.getTime()) ? null : d;
  }

  function fmtDateTime(value) {
    var d = parseDate(value);
    if (!d) return "—";
    return d.toLocaleString(undefined, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function fmtDate(value) {
    var d = parseDate(value);
    if (!d) return "—";
    return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
  }

  function fmtTime(value) {
    var d = parseDate(value);
    if (!d) return "";
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }

  function timeAgo(value) {
    var d = parseDate(value);
    if (!d) return "—";
    var diff = Math.max(0, Date.now() - d.getTime());
    var sec = Math.floor(diff / 1000);
    if (sec < 45) return "just now";
    var min = Math.floor(sec / 60);
    if (min < 60) return min + "m ago";
    var hr = Math.floor(min / 60);
    if (hr < 24) return hr + "h ago";
    var days = Math.floor(hr / 24);
    if (days === 1) return "yesterday";
    if (days < 7) return days + "d ago";
    return fmtDate(value);
  }

  /** Format a plain YYYY-MM-DD due date as Today / Tomorrow / Yesterday / Mar 3. */
  function fmtDueDate(dateStr) {
    if (!dateStr) return "";
    var parts = String(dateStr).split("-");
    if (parts.length !== 3) return dateStr;
    var d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    if (isNaN(d.getTime())) return dateStr;
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    var diffDays = Math.round((d - today) / 86400000);
    if (diffDays === 0) return "Today";
    if (diffDays === 1) return "Tomorrow";
    if (diffDays === -1) return "Yesterday";
    var opts = { month: "short", day: "numeric" };
    if (d.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    var text = d.toLocaleDateString(undefined, opts);
    if (diffDays < -1) text += " (" + Math.abs(diffDays) + "d overdue)";
    return text;
  }

  function fmtBytes(n) {
    var bytes = Number(n) || 0;
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function fmtDuration(ms) {
    if (ms === null || ms === undefined) return "—";
    if (ms < 1000) return Math.round(ms) + " ms";
    return (ms / 1000).toFixed(1) + " s";
  }

  function initials(name) {
    var parts = String(name || "").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  function truncate(text, max) {
    var s = String(text || "");
    if (s.length <= max) return s;
    return s.slice(0, Math.max(0, max - 1)).trimEnd() + "…";
  }

  function safeJson(value) {
    try {
      return JSON.stringify(value, null, 2);
    } catch (err) {
      return String(value);
    }
  }

  /** Minimal, safe markdown-ish renderer: escapes everything first, then adds
   *  paragraphs, bullet lists, **bold** and `code`. Used for AI text output. */
  function renderLite(text) {
    var lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
    var html = "";
    var para = [];
    var list = [];

    function inline(s) {
      return esc(s)
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/`([^`]+)`/g, "<code>$1</code>");
    }
    function flushPara() {
      if (!para.length) return;
      html += "<p>" + para.map(inline).join("<br>") + "</p>";
      para = [];
    }
    function flushList() {
      if (!list.length) return;
      html += "<ul>" + list.map(function (li) { return "<li>" + inline(li) + "</li>"; }).join("") + "</ul>";
      list = [];
    }

    lines.forEach(function (line) {
      var trimmed = line.trim();
      var bullet = trimmed.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
      if (bullet) {
        flushPara();
        list.push(bullet[1]);
      } else if (!trimmed) {
        flushPara();
        flushList();
      } else {
        flushList();
        para.push(line);
      }
    });
    flushPara();
    flushList();
    return html || "<p></p>";
  }

  /* ---------------------------------------------------------------------- */
  /* Domain labels                                                          */
  /* ---------------------------------------------------------------------- */

  var TOOL_LABELS = {
    create_lead: "Create lead",
    list_leads: "List leads",
    update_lead: "Update lead",
    update_lead_status: "Update lead status",
    delete_lead: "Delete lead",
    create_task: "Create task",
    list_tasks: "List tasks",
    update_task: "Update task",
    delete_task: "Delete task",
    analyze_email: "Analyze email",
    generate_email_reply: "Generate email reply",
    list_email_drafts: "List email drafts",
    get_dashboard_stats: "Dashboard stats",
    summarize_document: "Summarize document",
  };

  function toolLabel(name) {
    return TOOL_LABELS[name] || name || "Tool";
  }

  var STATUS_LABELS = {
    success: "Success",
    error: "Error",
    pending_confirmation: "Needs confirmation",
    cancelled: "Cancelled",
    in_progress: "Running",
    pending: "Pending",
    confirmed: "Confirmed",
  };

  function statusLabel(status) {
    return STATUS_LABELS[status] || status || "Unknown";
  }

  function statusBadgeClass(status) {
    return (
      {
        success: "badge-success",
        error: "badge-danger",
        pending_confirmation: "badge-warn",
        pending: "badge-warn",
        cancelled: "badge-neutral",
        in_progress: "badge-info",
        confirmed: "badge-success",
      }[status] || "badge-neutral"
    );
  }

  function statusIcon(status) {
    return (
      {
        success: "checkCircle",
        error: "xCircle",
        pending_confirmation: "alertTriangle",
        pending: "clock",
        cancelled: "xCircle",
        in_progress: "clock",
        confirmed: "checkCircle",
      }[status] || "info"
    );
  }

  function leadStatusBadge(status) {
    var map = { New: "badge-info", Contacted: "badge-warn", Qualified: "badge-violet", Converted: "badge-success" };
    return '<span class="badge ' + (map[status] || "badge-neutral") + '"><span class="dot"></span>' + esc(status) + "</span>";
  }

  function priorityBadge(priority) {
    var map = { High: "badge-danger", Medium: "badge-warn", Low: "badge-neutral" };
    return '<span class="badge ' + (map[priority] || "badge-neutral") + '">' + esc(priority) + "</span>";
  }

  function urgencyClass(urgency) {
    var key = String(urgency || "").toLowerCase();
    return key === "high" || key === "medium" || key === "low" ? "urgency-" + urgency : "urgency-Low";
  }

  /* ---------------------------------------------------------------------- */
  /* Toasts                                                                 */
  /* ---------------------------------------------------------------------- */

  function toast(message, type) {
    var kind = type || "info";
    var root = document.getElementById("toastRoot");
    if (!root) return;
    var ico = { success: "checkCircle", error: "alertCircle", warn: "alertTriangle", info: "info" }[kind] || "info";
    var node = document.createElement("div");
    node.className = "toast toast-" + kind;
    node.setAttribute("role", kind === "error" ? "alert" : "status");
    node.innerHTML =
      icon(ico) +
      '<div class="toast-body">' + esc(message) + "</div>" +
      '<button type="button" class="toast-close" aria-label="Dismiss notification">' + icon("x") + "</button>";

    var timer = null;
    function dismiss() {
      if (!node.isConnected) return;
      if (timer) clearTimeout(timer);
      node.classList.add("leaving");
      setTimeout(function () { node.remove(); }, 220);
    }
    node.querySelector(".toast-close").addEventListener("click", dismiss);
    root.appendChild(node);
    timer = setTimeout(dismiss, kind === "error" ? 8000 : 4200);
    while (root.children.length > 4) root.firstElementChild.remove();
  }

  /* ---------------------------------------------------------------------- */
  /* Modals                                                                 */
  /* ---------------------------------------------------------------------- */

  var modalStack = [];
  var modalSeq = 0;

  function onModalKeydown(event) {
    if (!modalStack.length) return;
    var top = modalStack[modalStack.length - 1];
    if (event.key === "Escape") {
      if (top.dismissible) {
        event.preventDefault();
        top.close();
      }
      return;
    }
    if (event.key !== "Tab") return;
    var focusables = top.el.querySelectorAll(
      'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
    );
    if (!focusables.length) return;
    var first = focusables[0];
    var last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function openModal(options) {
    var opts = options || {};
    var root = document.getElementById("modalRoot");
    if (!root) return { close: function () {} };
    if (!modalStack.length) document.addEventListener("keydown", onModalKeydown, true);

    var id = "modal-" + ++modalSeq;
    var backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.id = id;

    var sizeClass = opts.size === "sm" ? " modal-sm" : opts.size === "lg" ? " modal-lg" : "";
    backdrop.innerHTML =
      '<div class="modal' + sizeClass + '" role="dialog" aria-modal="true" aria-labelledby="' + id + '-title">' +
        '<div class="modal-head">' +
          (opts.icon ? '<div class="modal-icon ' + (opts.iconTone === "danger" ? "danger" : "") + '">' + icon(opts.icon) + "</div>" : "") +
          '<div class="modal-title-wrap">' +
            '<h2 class="modal-title" id="' + id + '-title">' + esc(opts.title || "") + "</h2>" +
            (opts.subtitle ? '<p class="modal-sub">' + esc(opts.subtitle) + "</p>" : "") +
          "</div>" +
          (opts.dismissible === false ? "" : '<button type="button" class="icon-btn ghost modal-x" aria-label="Close dialog">' + icon("x") + "</button>") +
        "</div>" +
        '<div class="modal-body">' + (opts.body || "") + "</div>" +
        (opts.footer ? '<div class="modal-foot">' + opts.footer + "</div>" : "") +
      "</div>";

    var previousFocus = document.activeElement;
    var modalEl = backdrop.querySelector(".modal");
    var closed = false;

    var entry = {
      el: modalEl,
      dismissible: opts.dismissible !== false,
      close: function () {
        if (closed) return;
        closed = true;
        var idx = modalStack.indexOf(entry);
        if (idx !== -1) modalStack.splice(idx, 1);
        if (!modalStack.length) document.removeEventListener("keydown", onModalKeydown, true);
        backdrop.remove();
        if (previousFocus && typeof previousFocus.focus === "function") {
          previousFocus.focus({ preventScroll: true });
        }
        if (typeof opts.onClose === "function") opts.onClose();
      },
    };

    backdrop.addEventListener("mousedown", function (event) {
      if (event.target === backdrop && entry.dismissible) entry.close();
    });
    var xBtn = backdrop.querySelector(".modal-x");
    if (xBtn) xBtn.addEventListener("click", function () { entry.close(); });

    root.appendChild(backdrop);
    modalStack.push(entry);

    var focusTarget =
      modalEl.querySelector("[data-autofocus]") ||
      modalEl.querySelector(".modal-body input:not([type=hidden]):not([disabled]), .modal-body textarea:not([disabled]), .modal-body select:not([disabled])") ||
      modalEl.querySelector(".modal-foot .btn") ||
      modalEl.querySelector(".modal-x");
    if (focusTarget) focusTarget.focus({ preventScroll: true });

    if (typeof opts.onMount === "function") opts.onMount(modalEl, entry.close);
    return entry;
  }

  function confirmDialog(options) {
    var opts = options || {};
    return new Promise(function (resolve) {
      var danger = opts.tone !== "primary";
      var settled = false;
      var entry = openModal({
        title: opts.title || "Are you sure?",
        size: "sm",
        icon: opts.icon || (danger ? "alertTriangle" : "info"),
        iconTone: danger ? "danger" : "",
        dismissible: true,
        body: '<div class="muted" style="font-size:13.5px;line-height:1.6;overflow-wrap:anywhere">' + (opts.html || esc(opts.message || "")) + "</div>",
        footer:
          '<button type="button" class="btn btn-secondary" data-act="cancel">' + esc(opts.cancelLabel || "Cancel") + "</button>" +
          '<button type="button" class="btn ' + (danger ? "btn-danger-solid" : "btn-primary") + '" data-act="ok">' + esc(opts.confirmLabel || "Confirm") + "</button>",
        onMount: function (modalEl, close) {
          var cancelBtn = modalEl.querySelector('[data-act="cancel"]');
          var okBtn = modalEl.querySelector('[data-act="ok"]');
          cancelBtn.addEventListener("click", function () {
            if (settled) return;
            settled = true;
            resolve(false);
            close();
          });
          okBtn.addEventListener("click", function () {
            if (settled) return;
            settled = true;
            resolve(true);
            close();
          });
          // If closed via Esc / backdrop, treat as cancel.
          var observer = new MutationObserver(function () {
            if (!modalEl.isConnected) {
              observer.disconnect();
              if (!settled) {
                settled = true;
                resolve(false);
              }
            }
          });
          var root = document.getElementById("modalRoot");
          if (root) observer.observe(root, { childList: true });
          cancelBtn.focus();
        },
      });
      return entry;
    });
  }

  /* ---------------------------------------------------------------------- */
  /* Misc                                                                   */
  /* ---------------------------------------------------------------------- */

  function setButtonLoading(btn, loading, loadingHtml) {
    if (!btn) return;
    if (loading) {
      if (!btn.dataset.originalHtml) btn.dataset.originalHtml = btn.innerHTML;
      btn.disabled = true;
      btn.classList.add("is-loading");
      btn.setAttribute("aria-busy", "true");
      btn.innerHTML = '<span class="spinner"></span>' + (loadingHtml || "Working…");
    } else {
      btn.disabled = false;
      btn.classList.remove("is-loading");
      btn.removeAttribute("aria-busy");
      if (btn.dataset.originalHtml) {
        btn.innerHTML = btn.dataset.originalHtml;
        delete btn.dataset.originalHtml;
      }
    }
  }

  function debounce(fn, wait) {
    var timer = null;
    return function () {
      var args = arguments;
      var ctx = this;
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () { fn.apply(ctx, args); }, wait);
    };
  }

  function emptyState(opts) {
    return (
      '<div class="empty-state">' +
        '<div class="empty-icon">' + icon(opts.icon || "sparkles") + "</div>" +
        "<h3>" + esc(opts.title || "") + "</h3>" +
        (opts.text ? "<p>" + esc(opts.text) + "</p>" : "") +
        (opts.actions ? '<div class="empty-actions">' + opts.actions + "</div>" : "") +
      "</div>"
    );
  }

  function errorBanner(err) {
    var message = err && err.message ? err.message : "Something went wrong.";
    return (
      '<div class="banner banner-danger" role="alert">' +
        icon("alertTriangle") +
        '<div class="banner-body"><div class="banner-title">Request failed</div><div class="banner-text">' + esc(message) + "</div></div>" +
      "</div>"
    );
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) {
      /* fall through to the legacy path below */
    }
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (err) {
      return false;
    }
  }

  GT.ui = {
    icon: icon,
    hydrateStaticIcons: hydrateStaticIcons,
    esc: esc,
    fmtDateTime: fmtDateTime,
    fmtDate: fmtDate,
    fmtTime: fmtTime,
    timeAgo: timeAgo,
    fmtDueDate: fmtDueDate,
    fmtBytes: fmtBytes,
    fmtDuration: fmtDuration,
    initials: initials,
    truncate: truncate,
    safeJson: safeJson,
    renderLite: renderLite,
    toolLabel: toolLabel,
    statusLabel: statusLabel,
    statusBadgeClass: statusBadgeClass,
    statusIcon: statusIcon,
    leadStatusBadge: leadStatusBadge,
    priorityBadge: priorityBadge,
    urgencyClass: urgencyClass,
    toast: toast,
    openModal: openModal,
    confirmDialog: confirmDialog,
    setButtonLoading: setButtonLoading,
    debounce: debounce,
    emptyState: emptyState,
    errorBanner: errorBanner,
    copyText: copyText,
    TOOL_LABELS: TOOL_LABELS,
  };
})();
