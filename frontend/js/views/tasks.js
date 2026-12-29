/* ==========================================================================
   View: Tasks — full CRUD + quick status actions against /api/tasks
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  var STATUSES = ["Pending", "In Progress", "Completed"];
  var PRIORITIES = ["Low", "Medium", "High"];
  var STATUS_BADGE = { Pending: "badge-info", "In Progress": "badge-warn", Completed: "badge-success" };
  var STATUS_COUNT_KEY = { Pending: "pending", "In Progress": "in_progress", Completed: "completed" };

  function p2(n) { return n < 10 ? "0" + n : String(n); }

  function localDateStr(offsetDays) {
    var d = new Date();
    d.setDate(d.getDate() + (offsetDays || 0));
    return d.getFullYear() + "-" + p2(d.getMonth() + 1) + "-" + p2(d.getDate());
  }

  function taskPayloadFromForm(formData) {
    return {
      title: formData.get("title") || "",
      description: formData.get("description") || "",
      priority: formData.get("priority") || "Medium",
      status: formData.get("status") || "Pending",
      due_date: formData.get("due_date") || null,
    };
  }

  GT.registerView("tasks", {
    title: "Tasks",
    subtitle: "Plan, prioritise and track follow-ups — create tasks here or through the AI agent",
    render: async function (host) {
      var state = {
        tasks: [],
        status: "",
        priority: "",
        counts: null,
        seq: 0,
        loaded: false,
        busy: {},
      };

      host.innerHTML =
        '<div class="toolbar">' +
          '<div class="tabs" id="taskTabs" role="tablist" aria-label="Filter tasks by status"></div>' +
          '<div class="spacer"></div>' +
          '<label class="sr-only" for="priorityFilter">Filter tasks by priority</label>' +
          '<select class="select select-sm" id="priorityFilter" style="width:auto;min-width:150px">' +
            '<option value="">All priorities</option>' +
            PRIORITIES.map(function (p) { return '<option value="' + esc(p) + '">' + esc(p) + " priority</option>"; }).join("") +
          "</select>" +
          '<button type="button" class="btn btn-primary" id="newTaskBtn">' + ui.icon("plus") + "New task</button>" +
        "</div>" +
        '<div id="tasksBody"></div>';

      var tabsEl = host.querySelector("#taskTabs");
      var priorityFilter = host.querySelector("#priorityFilter");
      var bodyEl = host.querySelector("#tasksBody");
      var newTaskBtn = host.querySelector("#newTaskBtn");

      /* ----------------------------- rendering --------------------------- */

      function renderTabs() {
        var c = state.counts;
        var tabs = [{ key: "", label: "All tasks", count: c ? c.total : null }].concat(
          STATUSES.map(function (s) {
            return { key: s, label: s, count: c ? c[STATUS_COUNT_KEY[s]] : null };
          })
        );
        tabsEl.innerHTML = tabs.map(function (t) {
          var active = state.status === t.key;
          return (
            '<button type="button" class="tab' + (active ? " active" : "") + '" role="tab" aria-selected="' + active + '" data-tab="' + esc(t.key) + '">' +
              esc(t.label) +
              (t.count !== null && t.count !== undefined ? '<span class="tab-count">' + esc(t.count) + "</span>" : "") +
            "</button>"
          );
        }).join("");
        tabsEl.querySelectorAll("[data-tab]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var key = btn.getAttribute("data-tab");
            if (key === state.status) return;
            state.status = key;
            renderTabs();
            refresh();
          });
        });
      }

      function dueHtml(task) {
        if (!task.due_date) return '<span class="dim">' + ui.icon("calendar") + " No due date</span>";
        var label = ui.fmtDueDate(task.due_date);
        return (
          '<span class="' + (task.is_overdue ? "due-overdue" : "") + '" title="Due ' + esc(task.due_date) + '">' +
            ui.icon("calendar") + " " + esc(label) +
            (task.is_overdue ? " · Overdue" : "") +
          "</span>"
        );
      }

      function rowHtml(task) {
        var done = task.status === "Completed";
        var busy = !!state.busy["t" + task.id];
        var primaryAction = "";
        if (task.status === "Pending") {
          primaryAction = '<button type="button" class="btn btn-secondary btn-sm" data-quick="In Progress" data-task-id="' + esc(task.id) + '"' + (busy ? " disabled" : "") + ">" + ui.icon("play") + 'Start</button>';
        } else if (task.status === "In Progress") {
          primaryAction = '<button type="button" class="btn btn-secondary btn-sm" data-quick="Completed" data-task-id="' + esc(task.id) + '"' + (busy ? " disabled" : "") + ">" + ui.icon("check") + 'Complete</button>';
        } else {
          primaryAction = '<button type="button" class="btn btn-secondary btn-sm" data-quick="Pending" data-task-id="' + esc(task.id) + '"' + (busy ? " disabled" : "") + ">" + ui.icon("rotateCcw") + 'Reopen</button>';
        }
        return (
          '<article class="task-row' + (done ? " done" : "") + '" data-task-row="' + esc(task.id) + '">' +
            '<button type="button" class="task-check" data-toggle-task="' + esc(task.id) + '"' + (busy ? " disabled" : "") +
              ' title="' + (done ? "Reopen task" : "Mark as completed") + '" aria-label="' + (done ? "Reopen task: " : "Mark completed: ") + esc(task.title) + '" aria-pressed="' + done + '">' +
              ui.icon("check") +
            "</button>" +
            '<div class="task-main">' +
              '<div class="task-title">' + esc(task.title) + "</div>" +
              (task.description ? '<div class="task-desc">' + esc(task.description) + "</div>" : "") +
              '<div class="task-meta">' +
                '<span class="badge ' + (STATUS_BADGE[task.status] || "badge-neutral") + '">' + esc(task.status) + "</span>" +
                ui.priorityBadge(task.priority) +
                dueHtml(task) +
                '<span class="dim" title="Created ' + esc(ui.fmtDateTime(task.created_at)) + '">· #' + esc(task.id) + " · added " + esc(ui.timeAgo(task.created_at)) + "</span>" +
              "</div>" +
            "</div>" +
            '<div class="task-actions">' +
              primaryAction +
              '<button type="button" class="icon-btn sm ghost" data-edit-task="' + esc(task.id) + '" title="Edit task" aria-label="Edit ' + esc(task.title) + '">' + ui.icon("edit") + "</button>" +
              '<button type="button" class="icon-btn sm ghost danger" data-del-task="' + esc(task.id) + '" title="Delete task" aria-label="Delete ' + esc(task.title) + '">' + ui.icon("trash") + "</button>" +
            "</div>" +
          "</article>"
        );
      }

      function renderBody() {
        if (!state.tasks.length) {
          var filtered = state.status || state.priority;
          bodyEl.innerHTML = "<div class=\"card\"><div class=\"card-body\">" + (filtered
            ? ui.emptyState({
                icon: "search",
                title: "No tasks match these filters",
                text: "Try a different status or priority, or clear the filters to see all tasks.",
                actions: '<button type="button" class="btn btn-secondary" id="clearTaskFilters">' + ui.icon("x") + "Clear filters</button>",
              })
            : ui.emptyState({
                icon: "checkSquare",
                title: "No tasks yet",
                text: "Create your first task with a due date and priority — or ask the AI Assistant: “Create a high-priority task to call Rahul tomorrow”.",
                actions:
                  '<button type="button" class="btn btn-primary" id="emptyNewTask">' + ui.icon("plus") + "Add your first task</button>" +
                  '<button type="button" class="btn btn-secondary" id="emptyAskAi">' + ui.icon("sparkles") + "Ask the AI Assistant</button>",
              })) + "</div></div>";
          var clearBtn = bodyEl.querySelector("#clearTaskFilters");
          if (clearBtn) clearBtn.addEventListener("click", function () {
            state.status = "";
            state.priority = "";
            priorityFilter.value = "";
            renderTabs();
            refresh();
          });
          var emptyNew = bodyEl.querySelector("#emptyNewTask");
          if (emptyNew) emptyNew.addEventListener("click", function () { openTaskModal(null); });
          var emptyAsk = bodyEl.querySelector("#emptyAskAi");
          if (emptyAsk) emptyAsk.addEventListener("click", function () {
            GT.prefillPrompt("Create a high-priority task to follow up with Rahul tomorrow.");
            GT.navigate("#/assistant");
          });
          return;
        }

        bodyEl.innerHTML =
          '<div class="task-list">' + state.tasks.map(rowHtml).join("") + "</div>" +
          '<p class="dim" style="font-size:12px;margin-top:12px;padding-left:2px">Showing ' + state.tasks.length +
            (filteredLabel() ? " · " + esc(filteredLabel()) : "") + " · open tasks appear first</p>";

        bodyEl.querySelectorAll("[data-toggle-task]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var id = Number(btn.getAttribute("data-toggle-task"));
            var task = state.tasks.find(function (t) { return t.id === id; });
            if (task) quickStatus(task, task.status === "Completed" ? "Pending" : "Completed");
          });
        });
        bodyEl.querySelectorAll("[data-quick]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var id = Number(btn.getAttribute("data-task-id"));
            var task = state.tasks.find(function (t) { return t.id === id; });
            if (task) quickStatus(task, btn.getAttribute("data-quick"));
          });
        });
        bodyEl.querySelectorAll("[data-edit-task]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var task = state.tasks.find(function (t) { return t.id === Number(btn.getAttribute("data-edit-task")); });
            if (task) openTaskModal(task);
          });
        });
        bodyEl.querySelectorAll("[data-del-task]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var task = state.tasks.find(function (t) { return t.id === Number(btn.getAttribute("data-del-task")); });
            if (task) deleteTask(task);
          });
        });
      }

      function filteredLabel() {
        var bits = [];
        if (state.status) bits.push("status: " + state.status);
        if (state.priority) bits.push("priority: " + state.priority);
        return bits.join(", ");
      }

      /* ----------------------------- data -------------------------------- */

      async function refresh() {
        var seq = ++state.seq;
        if (!state.loaded) {
          bodyEl.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading tasks…</span></div>';
        }
        var query = {};
        if (state.status) query.status = state.status;
        if (state.priority) query.priority = state.priority;
        try {
          var results = await Promise.all([
            api.get("/api/tasks", query),
            api.get("/api/dashboard").catch(function () { return null; }),
          ]);
          if (seq !== state.seq || !host.isConnected) return;
          state.loaded = true;
          state.tasks = results[0].tasks;
          if (results[1]) state.counts = results[1].stats.tasks;
          renderTabs();
          renderBody();
        } catch (err) {
          if (seq !== state.seq || !host.isConnected) return;
          renderTabs();
          bodyEl.innerHTML = ui.errorBanner(err) +
            '<div style="margin-top:12px"><button type="button" class="btn btn-secondary" id="retryTasks">' + ui.icon("refresh") + "Try again</button></div>";
          var retry = bodyEl.querySelector("#retryTasks");
          if (retry) retry.addEventListener("click", refresh);
        }
      }

      /* ----------------------------- actions ----------------------------- */

      async function quickStatus(task, nextStatus) {
        var key = "t" + task.id;
        if (state.busy[key]) return;
        state.busy[key] = true;
        renderBody();
        try {
          var data = await api.patch("/api/tasks/" + task.id, { status: nextStatus });
          ui.toast("Task #" + task.id + " → " + data.task.status + ".", "success");
        } catch (err) {
          ui.toast(err.message, "error");
        }
        delete state.busy[key];
        if (!host.isConnected) return;
        await refresh();
      }

      async function deleteTask(task) {
        var ok = await ui.confirmDialog({
          title: "Delete this task?",
          html: "<strong>" + esc(task.title) + "</strong>" +
            ' <span class="dim">(' + esc(task.status) + ", " + esc(task.priority) + " priority)</span> will be permanently removed. This cannot be undone.",
          confirmLabel: "Delete task",
        });
        if (!ok) return;
        try {
          await api.del("/api/tasks/" + task.id);
          ui.toast("Deleted task #" + task.id + ' ("' + task.title + '").', "success");
          await refresh();
        } catch (err) {
          ui.toast(err.message, "error");
          if (err.status === 404) refresh();
        }
      }

      /* ----------------------------- modal ------------------------------- */

      function openTaskModal(task) {
        var editing = !!task;
        var values = task || { title: "", description: "", priority: "Medium", status: "Pending", due_date: null };

        var body =
          '<form id="taskForm" novalidate autocomplete="off">' +
            '<div class="form-grid">' +
              '<div class="field span-2">' +
                '<label for="taskTitle">Title <span class="req">*</span></label>' +
                '<input class="input" id="taskTitle" name="title" maxlength="200" required placeholder="e.g. Follow up with Rahul about the proposal" value="' + esc(values.title) + '" data-autofocus>' +
                '<div class="field-error" data-error-for="title"></div>' +
              "</div>" +
              '<div class="field span-2">' +
                '<label for="taskDescription">Description</label>' +
                '<textarea class="textarea" id="taskDescription" name="description" rows="3" maxlength="4000" placeholder="Optional details, context or next steps…">' + esc(values.description || "") + "</textarea>" +
                '<div class="field-error" data-error-for="description"></div>' +
              "</div>" +
              '<div class="field">' +
                '<label for="taskPriority">Priority</label>' +
                '<select class="select" id="taskPriority" name="priority">' +
                  PRIORITIES.map(function (p) {
                    return '<option value="' + esc(p) + '"' + (values.priority === p ? " selected" : "") + ">" + esc(p) + "</option>";
                  }).join("") +
                "</select>" +
                '<div class="field-error" data-error-for="priority"></div>' +
              "</div>" +
              '<div class="field">' +
                '<label for="taskStatus">Status</label>' +
                '<select class="select" id="taskStatus" name="status">' +
                  STATUSES.map(function (s) {
                    return '<option value="' + esc(s) + '"' + (values.status === s ? " selected" : "") + ">" + esc(s) + "</option>";
                  }).join("") +
                "</select>" +
                '<div class="field-error" data-error-for="status"></div>' +
              "</div>" +
              '<div class="field span-2">' +
                '<label for="taskDue">Due date</label>' +
                '<div class="row-wrap" style="align-items:center">' +
                  '<input class="input" id="taskDue" name="due_date" type="date" value="' + esc(values.due_date || "") + '" style="max-width:200px">' +
                  '<div class="date-shortcuts" style="margin-top:0">' +
                    '<button type="button" class="date-chip" data-due="today">Today</button>' +
                    '<button type="button" class="date-chip" data-due="tomorrow">Tomorrow</button>' +
                    '<button type="button" class="date-chip" data-due="clear">No due date</button>' +
                  "</div>" +
                "</div>" +
                '<div class="field-error" data-error-for="due_date"></div>' +
              "</div>" +
            "</div>" +
            '<div class="form-error-box hidden" id="taskFormError"></div>' +
          "</form>";

        ui.openModal({
          title: editing ? "Edit task" : "New task",
          subtitle: editing ? "Task #" + task.id : "Saved to your task list",
          icon: editing ? "edit" : "checkSquare",
          size: "lg",
          body: body,
          footer:
            '<button type="button" class="btn btn-secondary" data-close>Cancel</button>' +
            '<button type="button" class="btn btn-primary" id="saveTaskBtn">' + ui.icon("check") + (editing ? "Save changes" : "Create task") + "</button>",
          onMount: function (modalEl, close) {
            var form = modalEl.querySelector("#taskForm");
            var saveBtn = modalEl.querySelector("#saveTaskBtn");
            var formError = modalEl.querySelector("#taskFormError");
            var dueInput = modalEl.querySelector("#taskDue");
            modalEl.querySelector("[data-close]").addEventListener("click", close);

            modalEl.querySelectorAll("[data-due]").forEach(function (chip) {
              chip.addEventListener("click", function () {
                var kind = chip.getAttribute("data-due");
                if (kind === "today") dueInput.value = localDateStr(0);
                else if (kind === "tomorrow") dueInput.value = localDateStr(1);
                else dueInput.value = "";
                dueInput.focus();
              });
            });

            function clearErrors() {
              modalEl.querySelectorAll("[data-error-for]").forEach(function (el) { el.textContent = ""; });
              modalEl.querySelectorAll(".invalid").forEach(function (el) { el.classList.remove("invalid"); });
              formError.classList.add("hidden");
              formError.textContent = "";
            }
            function showError(err) {
              if (err && err.field) {
                var slot = modalEl.querySelector('[data-error-for="' + err.field + '"]');
                var input = form.elements[err.field];
                if (slot) slot.textContent = err.message;
                if (input && input.classList) {
                  input.classList.add("invalid");
                  input.focus();
                }
                if (!slot) {
                  formError.textContent = err.message;
                  formError.classList.remove("hidden");
                }
              } else {
                formError.textContent = (err && err.message) || "The task could not be saved.";
                formError.classList.remove("hidden");
              }
            }

            async function submit() {
              clearErrors();
              var payload = taskPayloadFromForm(new FormData(form));
              if (!payload.title.trim()) {
                showError({ field: "title", message: "title is required." });
                return;
              }
              ui.setButtonLoading(saveBtn, true, "Saving…");
              try {
                var data = editing
                  ? await api.patch("/api/tasks/" + task.id, payload)
                  : await api.post("/api/tasks", payload);
                close();
                ui.toast(editing ? "Task #" + data.task.id + " updated." : "Task #" + data.task.id + ' created: "' + data.task.title + '".', "success");
                await refresh();
              } catch (err) {
                ui.setButtonLoading(saveBtn, false);
                showError(err);
                if (err.status === 404) refresh();
              }
            }

            saveBtn.addEventListener("click", submit);
            form.addEventListener("submit", function (event) {
              event.preventDefault();
              submit();
            });
          },
        });
      }

      /* ----------------------------- events ------------------------------ */

      newTaskBtn.addEventListener("click", function () { openTaskModal(null); });
      priorityFilter.addEventListener("change", function () {
        state.priority = priorityFilter.value;
        refresh();
      });

      /* ----------------------------- initial ----------------------------- */

      renderTabs();
      await refresh();
      if (!host.isConnected) return;
      if (GT.consumeIntent("new-task")) openTaskModal(null);
    },
  });
})();
