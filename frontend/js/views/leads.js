/* ==========================================================================
   View: CRM / Leads — full CRUD against /api/leads
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  var ALL_STATUSES = ["New", "Contacted", "Qualified", "Converted"];
  var STATUS_BADGE = { New: "badge-info", Contacted: "badge-warn", Qualified: "badge-violet", Converted: "badge-success" };

  function leadPayloadFromForm(formData) {
    return {
      name: formData.get("name") || "",
      email: formData.get("email") || "",
      company: formData.get("company") || "",
      requirements: formData.get("requirements") || "",
      status: formData.get("status") || "New",
    };
  }

  GT.registerView("leads", {
    title: "CRM / Leads",
    subtitle: "Every lead in your pipeline — add, edit, move status or remove",
    render: async function (host) {
      var state = {
        leads: [],
        status: "",
        search: "",
        counts: null,
        seq: 0,
        loaded: false,
      };

      host.innerHTML =
        '<div class="toolbar">' +
          '<div class="tabs" id="leadTabs" role="tablist" aria-label="Filter leads by status"></div>' +
          '<div class="spacer"></div>' +
          '<div class="search-box">' +
            '<label class="sr-only" for="leadSearch">Search leads</label>' +
            ui.icon("search") +
            '<input id="leadSearch" class="input" type="search" placeholder="Search name, company, email…" maxlength="100" autocomplete="off">' +
          "</div>" +
          '<button type="button" class="btn btn-primary" id="newLeadBtn">' + ui.icon("plus") + "New lead</button>" +
        "</div>" +
        '<div id="leadsBody"></div>';

      var tabsEl = host.querySelector("#leadTabs");
      var searchInput = host.querySelector("#leadSearch");
      var bodyEl = host.querySelector("#leadsBody");
      var newLeadBtn = host.querySelector("#newLeadBtn");

      /* ----------------------------- rendering --------------------------- */

      function renderTabs() {
        var c = state.counts;
        var tabs = [{ key: "", label: "All", count: c ? c.total : null }].concat(
          ALL_STATUSES.map(function (s) {
            return { key: s, label: s, count: c ? c[s.toLowerCase()] : null };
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

      function rowHtml(lead) {
        var options = ALL_STATUSES.map(function (s) {
          return '<option value="' + esc(s) + '"' + (s === lead.status ? " selected" : "") + ">" + esc(s) + "</option>";
        }).join("");
        return (
          '<tr data-lead-row="' + esc(lead.id) + '">' +
            "<td>" +
              '<div class="lead-name">' +
                '<span class="avatar-sm">' + esc(ui.initials(lead.name)) + "</span>" +
                '<div style="min-width:0">' +
                  '<div class="cell-title truncate" title="' + esc(lead.name) + '">' + esc(lead.name) + "</div>" +
                  '<div class="cell-sub truncate">' + (lead.company ? esc(lead.company) : '<span class="dim">No company</span>') + "</div>" +
                "</div>" +
              "</div>" +
            "</td>" +
            '<td class="hide-sm">' + (lead.email ? '<a class="link" href="mailto:' + esc(lead.email) + '">' + esc(lead.email) + "</a>" : '<span class="dim">—</span>') + "</td>" +
            '<td class="hide-sm"><div class="cell-wrap clamp-2" title="' + esc(lead.requirements || "") + '">' + (lead.requirements ? esc(lead.requirements) : '<span class="dim">No requirements noted</span>') + "</div></td>" +
            "<td>" +
              '<select class="status-select st-' + esc(lead.status) + '" data-status-lead="' + esc(lead.id) + '" aria-label="Status for ' + esc(lead.name) + '">' + options + "</select>" +
            "</td>" +
            '<td class="hide-sm nowrap dim" style="font-size:12.5px" title="Created ' + esc(ui.fmtDateTime(lead.created_at)) + '">' + esc(ui.timeAgo(lead.updated_at)) + "</td>" +
            '<td class="cell-actions">' +
              '<button type="button" class="icon-btn sm ghost" data-edit-lead="' + esc(lead.id) + '" title="Edit lead" aria-label="Edit ' + esc(lead.name) + '">' + ui.icon("edit") + "</button> " +
              '<button type="button" class="icon-btn sm ghost danger" data-del-lead="' + esc(lead.id) + '" title="Delete lead" aria-label="Delete ' + esc(lead.name) + '">' + ui.icon("trash") + "</button>" +
            "</td>" +
          "</tr>"
        );
      }

      function renderBody() {
        if (!state.leads.length) {
          var filtered = state.status || state.search;
          bodyEl.innerHTML = '<div class="card"><div class="card-body">' + (filtered
            ? ui.emptyState({
                icon: "search",
                title: "No leads match these filters",
                text: "Try a different status or search term, or clear the filters to see every lead.",
                actions: '<button type="button" class="btn btn-secondary" id="clearLeadFilters">' + ui.icon("x") + "Clear filters</button>",
              })
            : ui.emptyState({
                icon: "users",
                title: "No leads yet",
                text: "Add your first lead here, or ask the AI Assistant to add one for you — for example “Add a lead named Priya from Nair Interiors”.",
                actions:
                  '<button type="button" class="btn btn-primary" id="emptyNewLead">' + ui.icon("plus") + "Add your first lead</button>" +
                  '<button type="button" class="btn btn-secondary" id="emptyAskAi">' + ui.icon("sparkles") + "Ask the AI Assistant</button>",
              })) + "</div></div>";
          var clearBtn = bodyEl.querySelector("#clearLeadFilters");
          if (clearBtn) clearBtn.addEventListener("click", function () {
            state.status = "";
            state.search = "";
            searchInput.value = "";
            renderTabs();
            refresh();
          });
          var emptyNew = bodyEl.querySelector("#emptyNewLead");
          if (emptyNew) emptyNew.addEventListener("click", function () { openLeadModal(null); });
          var emptyAsk = bodyEl.querySelector("#emptyAskAi");
          if (emptyAsk) emptyAsk.addEventListener("click", function () {
            GT.prefillPrompt("Add a new lead named Priya Nair from Nair Interiors who needs a website redesign.");
            GT.navigate("#/assistant");
          });
          return;
        }

        bodyEl.innerHTML =
          '<div class="table-wrap">' +
            '<table class="data-table">' +
              "<thead><tr>" +
                "<th>Lead</th>" +
                '<th class="hide-sm">Email</th>' +
                '<th class="hide-sm">Requirements</th>' +
                "<th>Status</th>" +
                '<th class="hide-sm">Updated</th>' +
                '<th class="cell-actions"><span class="sr-only">Actions</span></th>' +
              "</tr></thead>" +
              "<tbody>" + state.leads.map(rowHtml).join("") + "</tbody>" +
            "</table>" +
          "</div>" +
          '<p class="dim" style="font-size:12px;margin-top:10px;padding-left:2px">Showing ' + state.leads.length +
            (filteredLabel() ? " · " + esc(filteredLabel()) : "") + ". Status changes are saved immediately.</p>";

        bodyEl.querySelectorAll("[data-status-lead]").forEach(function (select) {
          var original = select.value;
          select.addEventListener("change", async function () {
            var id = Number(select.getAttribute("data-status-lead"));
            var next = select.value;
            select.disabled = true;
            try {
              var data = await api.patch("/api/leads/" + id, { status: next });
              applyLeadUpdate(data.lead);
              ui.toast(data.lead.name + " is now " + data.lead.status + ".", "success");
              bumpCounts(original, next);
            } catch (err) {
              select.value = original;
              select.className = "status-select st-" + original;
              select.disabled = false;
              ui.toast(err.message, "error");
              if (err.status === 404) refresh();
            }
          });
        });
        bodyEl.querySelectorAll("[data-edit-lead]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var lead = state.leads.find(function (l) { return l.id === Number(btn.getAttribute("data-edit-lead")); });
            if (lead) openLeadModal(lead);
          });
        });
        bodyEl.querySelectorAll("[data-del-lead]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var lead = state.leads.find(function (l) { return l.id === Number(btn.getAttribute("data-del-lead")); });
            if (lead) deleteLead(lead);
          });
        });
      }

      function filteredLabel() {
        var bits = [];
        if (state.status) bits.push("status: " + state.status);
        if (state.search) bits.push('search: "' + state.search + '"');
        return bits.join(", ");
      }

      function applyLeadUpdate(updated) {
        state.leads = state.leads.map(function (l) { return l.id === updated.id ? updated : l; });
        if (state.status && updated.status !== state.status) {
          state.leads = state.leads.filter(function (l) { return l.id !== updated.id; });
        }
        renderBody();
      }

      function bumpCounts(fromStatus, toStatus) {
        if (!state.counts || fromStatus === toStatus) return;
        state.counts[fromStatus.toLowerCase()] -= 1;
        state.counts[toStatus.toLowerCase()] += 1;
        renderTabs();
      }

      /* ----------------------------- data -------------------------------- */

      async function refresh() {
        var seq = ++state.seq;
        if (!state.loaded) {
          bodyEl.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading leads…</span></div>';
        }
        var query = {};
        if (state.status) query.status = state.status;
        if (state.search) query.search = state.search;
        try {
          var results = await Promise.all([
            api.get("/api/leads", query),
            api.get("/api/dashboard").catch(function () { return null; }),
          ]);
          if (seq !== state.seq || !host.isConnected) return;
          state.loaded = true;
          state.leads = results[0].leads;
          if (results[1]) state.counts = results[1].stats.leads;
          renderTabs();
          renderBody();
        } catch (err) {
          if (seq !== state.seq || !host.isConnected) return;
          renderTabs();
          bodyEl.innerHTML = ui.errorBanner(err) +
            '<div style="margin-top:12px"><button type="button" class="btn btn-secondary" id="retryLeads">' + ui.icon("refresh") + "Try again</button></div>";
          var retry = bodyEl.querySelector("#retryLeads");
          if (retry) retry.addEventListener("click", refresh);
        }
      }

      /* ----------------------------- modal ------------------------------- */

      function openLeadModal(lead) {
        var editing = !!lead;
        var values = lead || { name: "", email: "", company: "", requirements: "", status: "New" };
        var statusOptions = ALL_STATUSES.map(function (s) {
          return '<option value="' + esc(s) + '"' + (values.status === s ? " selected" : "") + ">" + esc(s) + "</option>";
        }).join("");

        var body =
          '<form id="leadForm" novalidate autocomplete="off">' +
            '<div class="form-grid">' +
              '<div class="field span-2">' +
                '<label for="leadName">Name <span class="req">*</span></label>' +
                '<input class="input" id="leadName" name="name" maxlength="120" required placeholder="e.g. Rahul Sharma" value="' + esc(values.name) + '" data-autofocus>' +
                '<div class="field-error" data-error-for="name"></div>' +
              "</div>" +
              '<div class="field">' +
                '<label for="leadEmail">Email</label>' +
                '<input class="input" id="leadEmail" name="email" type="email" maxlength="200" placeholder="name@company.com" value="' + esc(values.email || "") + '">' +
                '<div class="field-error" data-error-for="email"></div>' +
              "</div>" +
              '<div class="field">' +
                '<label for="leadCompany">Company</label>' +
                '<input class="input" id="leadCompany" name="company" maxlength="160" placeholder="e.g. ABC Constructions" value="' + esc(values.company || "") + '">' +
                '<div class="field-error" data-error-for="company"></div>' +
              "</div>" +
              '<div class="field span-2">' +
                '<label for="leadRequirements">Requirements / notes</label>' +
                '<textarea class="textarea" id="leadRequirements" name="requirements" maxlength="4000" rows="4" placeholder="What does this lead need? e.g. Website redesign, SEO, timeline, budget…">' + esc(values.requirements || "") + "</textarea>" +
                '<div class="field-error" data-error-for="requirements"></div>' +
              "</div>" +
              '<div class="field span-2">' +
                '<label for="leadStatus">Pipeline status</label>' +
                '<select class="select" id="leadStatus" name="status">' + statusOptions + "</select>" +
                '<div class="field-error" data-error-for="status"></div>' +
              "</div>" +
            "</div>" +
            '<div class="form-error-box hidden" id="leadFormError"></div>' +
          "</form>";

        ui.openModal({
          title: editing ? "Edit lead" : "New lead",
          subtitle: editing ? "Lead #" + lead.id + " · saved straight to your CRM database" : "Saved straight to your CRM database",
          icon: editing ? "edit" : "users",
          size: "lg",
          body: body,
          footer:
            '<button type="button" class="btn btn-secondary" data-close>Cancel</button>' +
            '<button type="button" class="btn btn-primary" id="saveLeadBtn">' + ui.icon("check") + (editing ? "Save changes" : "Create lead") + "</button>",
          onMount: function (modalEl, close) {
            var form = modalEl.querySelector("#leadForm");
            var saveBtn = modalEl.querySelector("#saveLeadBtn");
            var formError = modalEl.querySelector("#leadFormError");
            modalEl.querySelector("[data-close]").addEventListener("click", close);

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
                formError.textContent = (err && err.message) || "The lead could not be saved.";
                formError.classList.remove("hidden");
              }
            }

            async function submit() {
              clearErrors();
              var payload = leadPayloadFromForm(new FormData(form));
              if (!payload.name.trim()) {
                showError({ field: "name", message: "name is required." });
                return;
              }
              ui.setButtonLoading(saveBtn, true, "Saving…");
              try {
                var data = editing
                  ? await api.patch("/api/leads/" + lead.id, payload)
                  : await api.post("/api/leads", payload);
                close();
                ui.toast(editing ? "Lead #" + data.lead.id + " updated." : "Lead #" + data.lead.id + " created for " + data.lead.name + ".", "success");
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

      async function deleteLead(lead) {
        var ok = await ui.confirmDialog({
          title: "Delete this lead?",
          html: "<strong>" + esc(lead.name) + "</strong>" + (lead.company ? " from " + esc(lead.company) : "") +
            ' <span class="dim">(status: ' + esc(lead.status) + ")</span> will be permanently removed from your CRM. This cannot be undone.",
          confirmLabel: "Delete lead",
        });
        if (!ok) return;
        try {
          await api.del("/api/leads/" + lead.id);
          ui.toast("Deleted lead #" + lead.id + " (" + lead.name + ").", "success");
          if (state.leads.length === 1 && state.counts) {
            /* keep counts fresh via refresh below */
          }
          await refresh();
        } catch (err) {
          ui.toast(err.message, "error");
          if (err.status === 404) refresh();
        }
      }

      /* ----------------------------- events ------------------------------ */

      newLeadBtn.addEventListener("click", function () { openLeadModal(null); });
      searchInput.addEventListener("input", ui.debounce(function () {
        state.search = searchInput.value.trim();
        refresh();
      }, 260));

      /* ----------------------------- initial ----------------------------- */

      renderTabs();
      await refresh();
      if (!host.isConnected) return;
      if (GT.consumeIntent("new-lead")) openLeadModal(null);
    },
  });
})();
