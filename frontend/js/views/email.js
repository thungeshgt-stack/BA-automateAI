/* ==========================================================================
   View: Email Assistant — rule-based analysis, AI reply generation, drafts.
   Endpoints: /api/emails, /api/emails/analyze, /api/emails/generate
   Drafts are stored locally. This app does not connect to an inbox or send email.
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  var FALLBACK_TONES = ["Professional", "Friendly", "Formal", "Concise", "Firm", "Apologetic"];

  function cell(label, valueHtml, extraClass) {
    return '<div class="analysis-cell' + (extraClass ? " " + extraClass : "") + '"><div class="k">' + esc(label) + '</div><div class="v">' + valueHtml + "</div></div>";
  }

  function analysisHtml(analysis, note) {
    if (!analysis) return "";
    var signals = (analysis.key_signals || []).length
      ? '<div class="row-wrap" style="margin-top:6px">' + analysis.key_signals.map(function (s) { return '<span class="chip">' + esc(s) + "</span>"; }).join("") + "</div>"
      : "";
    return (
      '<div class="analysis-result">' +
        '<div class="row-wrap" style="justify-content:space-between">' +
          '<div class="card-title">' + ui.icon("zap") + "Email analysis" + (note ? ' <span class="dim" style="font-weight:500">· ' + esc(note) + "</span>" : "") + "</div>" +
          '<div class="row-wrap">' +
            '<span class="badge badge-neutral">' + ui.icon("lock") + "Rule-based · no AI needed</span>" +
            '<span class="badge urgency-' + esc(analysis.urgency) + '">Urgency: ' + esc(analysis.urgency) + "</span>" +
          "</div>" +
        "</div>" +
        '<div class="analysis-grid">' +
          cell("Intent", esc(analysis.intent_label || analysis.intent)) +
          cell("Sentiment", esc(analysis.sentiment || "Neutral")) +
          cell("Suggested action", esc(analysis.suggested_action || "—"), "span-2") +
          cell("Summary", esc(analysis.summary || "—"), "span-2") +
          cell("Why this urgency", esc(analysis.urgency_reason || "—") + signals, "span-2") +
        "</div>" +
      "</div>"
    );
  }

  function draftBadge(source) {
    return source === "ai"
      ? '<span class="badge badge-violet">' + ui.icon("sparkles") + "AI-generated</span>"
      : '<span class="badge badge-neutral">' + ui.icon("edit") + "Manual</span>";
  }

  function emailPayloadFromSubject(subject) {
    return String(subject || "").replace(/\s+/g, " ").trim();
  }

  GT.registerView("email", {
    title: "Email Assistant",
    subtitle: "Analyze incoming email, generate AI reply drafts and edit them — drafts only, nothing is sent",
    render: async function (host) {
      await GT.ensureAiStatus();

      var state = {
        tones: FALLBACK_TONES.slice(),
        drafts: [],
        search: "",
        seq: 0,
        editor: null, // { mode: "saved" | "new", id?, subject, body, tone, original_email, source?, analysis?, updated_at? }
        dirty: false,
        saving: false,
        generating: false,
        analyzing: false,
        analysis: null,
        analysisNote: "",
        analysisError: null,
      };

      host.innerHTML =
        '<div class="note-strip">' + ui.icon("info") +
          "<span><b>Drafts only.</b> Email Assistant writes and saves reply drafts inside GT Automate AI. It does not connect to Gmail or any inbox, and it cannot send email. Copy a finished draft into your own email app to send it.</span>" +
        "</div>" +
        '<div class="email-layout">' +
          '<div class="stack">' +
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("mail") + "Incoming email</div>" +
                '<div class="card-sub">Paste the email you received. Analysis is rule-based and works without AI; AI reply generation needs the configured provider.</div></div></div>' +
              '<div class="card-body">' +
                '<div class="stack-sm">' +
                  '<div class="field"><label for="emailSubject">Subject <span class="dim">(optional)</span></label>' +
                    '<input class="input" id="emailSubject" maxlength="300" placeholder="e.g. Website quotation request" autocomplete="off"></div>' +
                  '<div class="field"><label for="emailText">Email text <span class="req">*</span></label>' +
                    '<textarea class="textarea" id="emailText" rows="7" maxlength="20000" placeholder="Paste the customer’s email here…"></textarea>' +
                    '<div class="row" style="justify-content:space-between"><span class="hint">Intent, urgency and suggested action are detected from the text.</span>' +
                    '<span class="char-count" id="emailTextCount">0 / 20000</span></div></div>' +
                "</div>" +
                '<details class="original-toggle" id="replyOptions">' +
                  "<summary>" + ui.icon("chevronRight") + "Reply options — tone, instructions, signature</summary>" +
                  '<div class="form-grid" style="padding:4px 12px 12px">' +
                    '<div class="field"><label for="replyTone">Tone</label><select class="select" id="replyTone"></select></div>' +
                    '<div class="field"><label for="senderName">Your name</label><input class="input" id="senderName" maxlength="120" placeholder="e.g. Rahul Sharma" autocomplete="off"></div>' +
                    '<div class="field"><label for="senderTitle">Your title</label><input class="input" id="senderTitle" maxlength="120" placeholder="e.g. Founder" autocomplete="off"></div>' +
                    '<div class="field"><label for="senderCompany">Company</label><input class="input" id="senderCompany" maxlength="160" placeholder="e.g. GT Automate" autocomplete="off"></div>' +
                    '<div class="field span-2"><label for="replyInstructions">Extra instructions</label>' +
                      '<textarea class="textarea" id="replyInstructions" rows="2" maxlength="1000" placeholder="e.g. Mention we can start next week and also offer SEO."></textarea></div>' +
                  "</div>" +
                "</details>" +
                '<div class="row-wrap" style="margin-top:14px">' +
                  '<button type="button" class="btn btn-secondary" id="analyzeBtn">' + ui.icon("zap") + "Analyze email</button>" +
                  '<button type="button" class="btn btn-primary" id="generateBtn">' + ui.icon("sparkles") + "Generate AI reply</button>" +
                "</div>" +
                '<div id="analysisPanel"></div>' +
              "</div>" +
            "</section>" +
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("folder") + 'Saved drafts <span class="badge badge-neutral" id="draftCount">0</span></div>' +
                '<div class="card-sub">Stored in your local database</div></div>' +
                '<button type="button" class="btn btn-secondary btn-sm" id="newDraftBtn">' + ui.icon("plus") + "New draft</button></div>" +
              '<div class="card-body">' +
                '<div class="search-box" style="max-width:none;margin-bottom:12px">' + ui.icon("search") +
                  '<label class="sr-only" for="draftSearch">Search drafts</label>' +
                  '<input class="input input-sm" id="draftSearch" type="search" maxlength="100" placeholder="Search drafts by subject, body or original email…" autocomplete="off"></div>' +
                '<div class="draft-list" id="draftList"></div>' +
              "</div>" +
            "</section>" +
          "</div>" +
          '<section class="card" id="editorCard" aria-live="polite"><div id="editorBody"></div></section>' +
        "</div>";

      var subjectEl = host.querySelector("#emailSubject");
      var textEl = host.querySelector("#emailText");
      var textCount = host.querySelector("#emailTextCount");
      var replyOptions = host.querySelector("#replyOptions");
      var replyTone = host.querySelector("#replyTone");
      var senderName = host.querySelector("#senderName");
      var senderTitle = host.querySelector("#senderTitle");
      var senderCompany = host.querySelector("#senderCompany");
      var replyInstructions = host.querySelector("#replyInstructions");
      var analyzeBtn = host.querySelector("#analyzeBtn");
      var generateBtn = host.querySelector("#generateBtn");
      var analysisPanel = host.querySelector("#analysisPanel");
      var draftList = host.querySelector("#draftList");
      var draftCount = host.querySelector("#draftCount");
      var draftSearch = host.querySelector("#draftSearch");
      var newDraftBtn = host.querySelector("#newDraftBtn");
      var editorBody = host.querySelector("#editorBody");

      /* ----------------------------- tones -------------------------------- */

      function fillToneOptions(select) {
        var current = select.value;
        select.innerHTML = state.tones.map(function (t) {
          return '<option value="' + esc(t) + '">' + esc(t) + "</option>";
        }).join("");
        if (current && state.tones.indexOf(current) !== -1) select.value = current;
      }

      function toneSelectHtml(selected, allowNone) {
        var options = state.tones.slice();
        if (selected && options.indexOf(selected) === -1) options.push(selected);
        return (allowNone ? '<option value="">— No tone —</option>' : "") +
          options.map(function (t) {
            return '<option value="' + esc(t) + '"' + (t === selected ? " selected" : "") + ">" + esc(t) + "</option>";
          }).join("");
      }

      /* ----------------------------- analysis panel ----------------------- */

      function renderAnalysisPanel() {
        if (state.analysisError) {
          var err = state.analysisError;
          analysisPanel.innerHTML =
            '<div class="banner banner-danger" style="margin-top:14px" role="alert">' + ui.icon(err.code === "ai_not_configured" ? "key" : "alertTriangle") +
              '<div class="banner-body"><div class="banner-title">' +
                (err.code === "ai_not_configured" ? "AI provider is not configured" : "That request could not be completed") +
              "</div>" +
              '<div class="banner-text">' + esc(err.message) + "</div>" +
              (err.code === "ai_not_configured"
                ? '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>"
                : "") +
            "</div></div>";
          return;
        }
        if (state.analysis) {
          analysisPanel.innerHTML = analysisHtml(state.analysis, state.analysisNote) +
            (state.analysisNote && state.analysisNote.indexOf("Draft #") === 0
              ? '<p class="hint" style="margin-top:8px">The same analysis is saved with the draft. Open it on the right to edit or copy the reply.</p>'
              : "");
          return;
        }
        analysisPanel.innerHTML = "";
      }

      /* ----------------------------- drafts list -------------------------- */

      function updateDraftCount() {
        draftCount.textContent = String(state.drafts.length);
      }

      function renderDraftList() {
        if (!state.drafts.length) {
          draftList.innerHTML = state.search
            ? '<div class="cta-empty"><p class="dim" style="font-size:13px">No drafts match “' + esc(state.search) + "”.</p></div>"
            : '<div class="cta-empty"><p class="dim" style="font-size:13px">No saved drafts yet. Generate an AI reply from an incoming email, or write one manually.</p>' +
              '<button type="button" class="btn btn-secondary btn-sm" data-new-draft>' + ui.icon("plus") + "Write a manual draft</button></div>";
          var emptyNew = draftList.querySelector("[data-new-draft]");
          if (emptyNew) emptyNew.addEventListener("click", newDraft);
          return;
        }
        draftList.innerHTML = state.drafts.map(function (d) {
          var active = state.editor && state.editor.mode === "saved" && state.editor.id === d.id;
          return (
            '<div class="draft-item' + (active ? " active" : "") + '">' +
              '<button type="button" class="draft-item-main" data-draft-open="' + esc(d.id) + '">' +
                '<div class="draft-item-subject">' + esc(d.subject || "(No subject)") + "</div>" +
                '<div class="draft-item-preview">' + esc(ui.truncate((d.body || "").replace(/\s+/g, " "), 150)) + "</div>" +
                '<div class="draft-item-meta">' + draftBadge(d.source) +
                  (d.tone ? '<span class="badge badge-neutral">' + esc(d.tone) + "</span>" : "") +
                  "<span>Draft #" + esc(d.id) + " · " + esc(ui.timeAgo(d.updated_at)) + "</span>" +
                "</div>" +
              "</button>" +
              '<button type="button" class="icon-btn sm ghost danger" data-draft-del="' + esc(d.id) + '" title="Delete draft" aria-label="Delete draft #' + esc(d.id) + '">' + ui.icon("trash") + "</button>" +
            "</div>"
          );
        }).join("");
        draftList.querySelectorAll("[data-draft-open]").forEach(function (btn) {
          btn.addEventListener("click", function () { selectDraft(Number(btn.getAttribute("data-draft-open"))); });
        });
        draftList.querySelectorAll("[data-draft-del]").forEach(function (btn) {
          btn.addEventListener("click", function () { deleteDraft(Number(btn.getAttribute("data-draft-del"))); });
        });
      }

      /* ----------------------------- editor ------------------------------- */

      function markDirty() {
        if (state.dirty) return;
        state.dirty = true;
        var badge = editorBody.querySelector("#dirtyBadge");
        if (badge) badge.classList.remove("hidden");
      }

      function showEditorError(err) {
        var box = editorBody.querySelector("#editorError");
        if (!box) { ui.toast((err && err.message) || "The draft could not be saved.", "error"); return; }
        box.textContent = (err && err.message) || "The draft could not be saved.";
        box.classList.remove("hidden");
        if (err && err.field) {
          var field = editorBody.querySelector("#edit" + err.field.charAt(0).toUpperCase() + err.field.slice(1));
          if (field && field.classList) {
            field.classList.add("invalid");
            field.focus();
          }
        }
      }

      function clearEditorError() {
        var box = editorBody.querySelector("#editorError");
        if (box) { box.textContent = ""; box.classList.add("hidden"); }
        editorBody.querySelectorAll(".invalid").forEach(function (el) { el.classList.remove("invalid"); });
      }

      function renderEditor() {
        var ed = state.editor;
        if (!ed) {
          editorBody.innerHTML =
            '<div class="card-body">' +
              ui.emptyState({
                icon: "mail",
                title: "No draft open",
                text: "Generate a reply to an incoming email or start a manual draft. Drafts open here so you can edit, copy or delete them.",
                actions: '<button type="button" class="btn btn-secondary" id="emptyNewDraft">' + ui.icon("plus") + "Write a draft manually</button>",
              }) +
            "</div>";
          var emptyBtn = editorBody.querySelector("#emptyNewDraft");
          if (emptyBtn) emptyBtn.addEventListener("click", newDraft);
          return;
        }

        var isNew = ed.mode === "new";
        var title = isNew ? "New manual draft" : "Reply draft";
        var headRight = isNew
          ? ""
          : '<div class="draft-toolbar">' +
              '<button type="button" class="btn btn-secondary btn-sm" id="copyDraftBtn">' + ui.icon("copy") + "Copy reply</button>" +
              '<button type="button" class="btn btn-danger btn-sm" id="deleteDraftBtn">' + ui.icon("trash") + "Delete</button>" +
            "</div>";

        var analysisBlock = (!isNew && ed.analysis) ? analysisHtml(ed.analysis, "saved with draft #" + ed.id) : "";
        var originalBlock = "";
        if (!isNew && ed.original_email) {
          originalBlock =
            '<details class="original-toggle"><summary>' + ui.icon("chevronRight") + "Original incoming email</summary>" +
              '<div class="original-body">' + esc(ed.original_email) + "</div></details>";
        } else if (isNew) {
          originalBlock =
            '<details class="original-toggle"><summary>' + ui.icon("chevronRight") + "Attach the original email (optional)</summary>" +
              '<div style="padding:0 12px 12px"><textarea class="textarea" id="editOriginal" rows="4" maxlength="20000" placeholder="Paste the email you are replying to (optional)…"></textarea></div></details>';
        }

        editorBody.innerHTML =
          '<div class="card-head">' +
            '<div><div class="card-title">' + ui.icon("edit") + " " + esc(title) +
              (!isNew ? " " + draftBadge(ed.source) : "") +
              ' <span class="badge badge-warn hidden" id="dirtyBadge">Unsaved changes</span></div>' +
              '<div class="card-sub">' + (isNew ? "Saved as a manual draft — nothing is sent" : "Draft #" + esc(ed.id) + " · updated " + esc(ui.timeAgo(ed.updated_at))) + "</div></div>" +
            headRight +
          "</div>" +
          '<div class="card-body">' +
            '<div class="form-error-box hidden" id="editorError" role="alert"></div>' +
            '<div class="stack-sm">' +
              '<div class="field"><label for="editSubject">Subject</label>' +
                '<input class="input" id="editSubject" maxlength="300" placeholder="e.g. Re: Website quotation" autocomplete="off"></div>' +
              '<div class="field" style="max-width:240px"><label for="editTone">Tone</label>' +
                '<select class="select select-sm" id="editTone">' + toneSelectHtml(ed.tone || "", isNew) + "</select></div>" +
              '<div class="field"><label for="editBody">Reply body <span class="req">*</span></label>' +
                '<textarea class="textarea draft-body-area" id="editBody" maxlength="20000" placeholder="Write the reply here…"></textarea>' +
                '<div class="row" style="justify-content:space-between"><span class="hint">Plain text. Copy it into your own email app when you are ready to send.</span>' +
                '<span class="char-count" id="editBodyCount"></span></div></div>' +
            "</div>" +
            originalBlock +
            analysisBlock +
            '<div class="form-actions" style="justify-content:flex-start">' +
              '<button type="button" class="btn btn-primary" id="saveDraftBtn">' + ui.icon("check") + (isNew ? "Save draft" : "Save changes") + "</button>" +
              (isNew ? '<button type="button" class="btn btn-secondary" id="discardDraftBtn">Discard</button>' : "") +
            "</div>" +
          "</div>";

        var subj = editorBody.querySelector("#editSubject");
        var tone = editorBody.querySelector("#editTone");
        var bodyEl = editorBody.querySelector("#editBody");
        var originalEl = editorBody.querySelector("#editOriginal");
        var bodyCount = editorBody.querySelector("#editBodyCount");
        var saveBtn = editorBody.querySelector("#saveDraftBtn");

        subj.value = ed.subject || "";
        bodyEl.value = ed.body || "";
        if (originalEl) originalEl.value = ed.original_email || "";
        if (isNew) tone.value = ed.tone || "";

        function updateBodyCount() {
          bodyCount.textContent = bodyEl.value.length + " / 20000";
        }
        updateBodyCount();

        subj.addEventListener("input", function () { ed.subject = subj.value; markDirty(); });
        bodyEl.addEventListener("input", function () { ed.body = bodyEl.value; updateBodyCount(); markDirty(); });
        tone.addEventListener("change", function () { ed.tone = tone.value; markDirty(); });
        if (originalEl) originalEl.addEventListener("input", function () { ed.original_email = originalEl.value; markDirty(); });
        saveBtn.addEventListener("click", function () { saveDraft(); });
        bodyEl.addEventListener("keydown", function (event) {
          if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
            event.preventDefault();
            saveDraft();
          }
        });

        if (isNew) {
          var discard = editorBody.querySelector("#discardDraftBtn");
          if (discard) discard.addEventListener("click", function () { discardEditor(); });
        } else {
          var copyBtn = editorBody.querySelector("#copyDraftBtn");
          if (copyBtn) copyBtn.addEventListener("click", async function () {
            var ok = await ui.copyText(ed.body || "");
            ui.toast(ok ? "Reply copied to the clipboard." : "Could not access the clipboard in this browser.", ok ? "success" : "error");
          });
          var delBtn = editorBody.querySelector("#deleteDraftBtn");
          if (delBtn) delBtn.addEventListener("click", function () { deleteDraft(ed.id); });
        }
      }

      /* ----------------------------- editor actions ----------------------- */

      async function confirmDiscard() {
        if (!state.dirty) return true;
        return ui.confirmDialog({
          title: "Discard unsaved changes?",
          message: "The open draft has edits that have not been saved yet.",
          confirmLabel: "Discard changes",
          cancelLabel: "Keep editing",
        });
      }

      async function selectDraft(id, opts) {
        var options = opts || {};
        if (state.saving) return;
        if (!options.force && !(await confirmDiscard())) return;
        var draft = state.drafts.find(function (d) { return d.id === id; });
        if (!draft) {
          state.editor = null;
          state.dirty = false;
          renderDraftList();
          renderEditor();
          return;
        }
        state.editor = {
          mode: "saved",
          id: draft.id,
          subject: draft.subject || "",
          body: draft.body || "",
          tone: draft.tone || "",
          original_email: draft.original_email || "",
          source: draft.source,
          analysis: draft.analysis || null,
          updated_at: draft.updated_at,
        };
        state.dirty = false;
        renderDraftList();
        renderEditor();
      }

      async function newDraft() {
        if (state.saving) return;
        if (!(await confirmDiscard())) return;
        state.editor = {
          mode: "new",
          subject: "",
          body: "",
          tone: "Professional",
          original_email: "",
        };
        state.dirty = false;
        renderDraftList();
        renderEditor();
        var subj = editorBody.querySelector("#editSubject");
        if (subj) {
          subj.focus();
          if (window.matchMedia && window.matchMedia("(max-width: 920px)").matches) {
            editorBody.scrollIntoView({ behavior: "smooth", block: "start" });
          }
        }
      }

      async function discardEditor() {
        if (!state.dirty) { await closeEditor(); return; }
        var ok = await ui.confirmDialog({
          title: "Discard this draft?",
          message: "The unsaved manual draft will be thrown away.",
          confirmLabel: "Discard draft",
          cancelLabel: "Keep writing",
        });
        if (ok) await closeEditor();
      }

      async function closeEditor() {
        state.editor = null;
        state.dirty = false;
        if (state.drafts.length) {
          await selectDraft(state.drafts[0].id, { force: true, silent: true });
        } else {
          renderDraftList();
          renderEditor();
        }
      }

      async function saveDraft() {
        if (state.saving || !state.editor) return;
        clearEditorError();
        var ed = state.editor;
        if (!String(ed.body || "").trim()) {
          showEditorError({ field: "body", message: "Write the reply body before saving the draft." });
          return;
        }
        var saveBtn = editorBody.querySelector("#saveDraftBtn");
        var wasNew = ed.mode === "new";
        state.saving = true;
        ui.setButtonLoading(saveBtn, true, "Saving…");
        var data;
        try {
          if (wasNew) {
            var payload = { subject: ed.subject || "", body: ed.body, tone: ed.tone || "" };
            if (ed.original_email && ed.original_email.trim()) payload.original_email = ed.original_email;
            data = await api.post("/api/emails", payload);
          } else {
            data = await api.patch("/api/emails/" + ed.id, { subject: ed.subject || "", body: ed.body, tone: ed.tone || "" });
          }
        } catch (err) {
          state.saving = false;
          ui.setButtonLoading(saveBtn, false);
          showEditorError(err);
          if (err.status === 404) {
            await loadDrafts();
            if (!state.drafts.some(function (d) { return d.id === ed.id; })) {
              state.editor = null;
              renderDraftList();
              renderEditor();
            }
          }
          return;
        }
        state.saving = false;
        state.dirty = false;
        ui.toast(wasNew ? "Draft #" + data.draft.id + " saved." : "Draft #" + data.draft.id + " saved.", "success");
        await loadDrafts();
        await selectDraft(data.draft.id, { force: true, silent: true });
      }

      async function deleteDraft(id) {
        if (state.saving) return;
        var draft = state.drafts.find(function (d) { return d.id === id; });
        var ok = await ui.confirmDialog({
          title: "Delete this draft?",
          html: "Draft <strong>#" + esc(id) + "</strong>" + (draft && draft.subject ? " (“" + esc(draft.subject) + "”)" : "") +
            " will be permanently removed from your saved drafts. This cannot be undone.",
          confirmLabel: "Delete draft",
        });
        if (!ok) return;
        try {
          await api.del("/api/emails/" + id);
          ui.toast("Draft #" + id + " deleted.", "success");
          var wasOpen = state.editor && state.editor.mode === "saved" && state.editor.id === id;
          if (wasOpen) {
            state.editor = null;
            state.dirty = false;
          }
          await loadDrafts();
          if (wasOpen) {
            if (state.drafts.length) await selectDraft(state.drafts[0].id, { force: true, silent: true });
            else { renderDraftList(); renderEditor(); }
          } else {
            renderDraftList();
          }
        } catch (err) {
          ui.toast(err.message, "error");
          if (err.status === 404) {
            if (state.editor && state.editor.mode === "saved" && state.editor.id === id) { state.editor = null; renderEditor(); }
            await loadDrafts();
          }
        }
      }

      /* ----------------------------- data loading ------------------------- */

      async function loadDrafts() {
        var seq = ++state.seq;
        try {
          var data = await api.get("/api/emails", { search: state.search || undefined });
          if (seq !== state.seq || !host.isConnected) return;
          state.drafts = data.drafts || [];
          if (Array.isArray(data.tones) && data.tones.length) state.tones = data.tones;
          if (!replyTone.options.length) fillToneOptions(replyTone);
          updateDraftCount();
          renderDraftList();
        } catch (err) {
          if (seq !== state.seq || !host.isConnected) return;
          draftList.innerHTML = ui.errorBanner(err) +
            '<div style="margin-top:10px"><button type="button" class="btn btn-secondary btn-sm" id="retryDrafts">' + ui.icon("refresh") + "Try again</button></div>";
          var retry = draftList.querySelector("#retryDrafts");
          if (retry) retry.addEventListener("click", loadDrafts);
        }
      }

      /* ----------------------------- compose actions ---------------------- */

      function actionButtonsBusy() {
        ui.setButtonLoading(analyzeBtn, state.analyzing, "Analyzing…");
        ui.setButtonLoading(generateBtn, state.generating, "Generating reply…");
      }

      function readCompose() {
        return {
          email_text: textEl.value,
          subject: subjectEl.value.trim(),
          tone: replyTone.value || "Professional",
          instructions: replyInstructions.value.trim(),
          sender_name: senderName.value.trim(),
          sender_title: senderTitle.value.trim(),
          company: senderCompany.value.trim(),
        };
      }

      async function analyzeEmail() {
        if (state.analyzing || state.generating) return;
        var compose = readCompose();
        if (!compose.email_text.trim()) {
          state.analysis = null;
          state.analysisError = { code: "validation_error", message: "Paste the incoming email text first, then analyze it." };
          renderAnalysisPanel();
          textEl.focus();
          return;
        }
        state.analyzing = true;
        state.analysisError = null;
        actionButtonsBusy();
        try {
          var payload = { email_text: compose.email_text };
          if (compose.subject) payload.subject = compose.subject;
          var data = await api.post("/api/emails/analyze", payload);
          if (!host.isConnected) return;
          state.analysis = data.analysis;
          state.analysisNote = "";
        } catch (err) {
          state.analysis = null;
          state.analysisError = { code: err.code, message: err.message };
        } finally {
          state.analyzing = false;
          if (host.isConnected) {
            actionButtonsBusy();
            renderAnalysisPanel();
          }
        }
      }

      async function generateReply() {
        if (state.generating || state.analyzing) return;
        var compose = readCompose();
        if (!compose.email_text.trim()) {
          state.analysis = null;
          state.analysisError = { code: "validation_error", message: "Paste the incoming email text first, then generate a reply." };
          renderAnalysisPanel();
          textEl.focus();
          return;
        }
        if (!(await confirmDiscard())) return;
        state.generating = true;
        state.analysisError = null;
        actionButtonsBusy();
        try {
          var payload = { email_text: compose.email_text, tone: compose.tone };
          if (compose.subject) payload.subject = compose.subject;
          if (compose.instructions) payload.instructions = compose.instructions;
          if (compose.sender_name) payload.sender_name = compose.sender_name;
          if (compose.sender_title) payload.sender_title = compose.sender_title;
          if (compose.company) payload.company = compose.company;
          var data = await api.post("/api/emails/generate", payload);
          if (!host.isConnected) return;
          state.generating = false;
          state.analysis = data.analysis || null;
          state.analysisNote = "Draft #" + data.draft.id;
          state.dirty = false;
          ui.toast("Draft #" + data.draft.id + " generated and saved.", "success");
          actionButtonsBusy();
          renderAnalysisPanel();
          await loadDrafts();
          await selectDraft(data.draft.id, { force: true });
        } catch (err) {
          state.generating = false;
          state.analysis = null;
          state.analysisError = { code: err.code, message: err.message };
          if (err.code === "ai_not_configured") {
            try { await GT.refreshAiStatus(); } catch (e) { /* sidebar status only */ }
          }
          if (!host.isConnected) return;
          actionButtonsBusy();
          renderAnalysisPanel();
        }
      }

      /* ----------------------------- events ------------------------------- */

      host.querySelectorAll("details.original-toggle > summary").forEach(function (summary) {
        summary.addEventListener("click", function () {
          var ico = summary.querySelector("svg");
          if (ico) ico.style.transform = summary.parentElement.open ? "" : "rotate(90deg)";
        });
      });
      replyOptions.addEventListener("toggle", function () {
        var ico = replyOptions.querySelector(":scope > summary svg");
        if (ico) ico.style.transform = replyOptions.open ? "rotate(90deg)" : "";
      });

      textEl.addEventListener("input", function () {
        textCount.textContent = textEl.value.length + " / 20000";
      });
      analyzeBtn.addEventListener("click", analyzeEmail);
      generateBtn.addEventListener("click", generateReply);
      newDraftBtn.addEventListener("click", newDraft);
      draftSearch.addEventListener("input", ui.debounce(function () {
        state.search = draftSearch.value.trim();
        loadDrafts();
      }, 250));

      /* ----------------------------- initial ------------------------------ */

      fillToneOptions(replyTone);
      replyTone.value = "Professional";
      actionButtonsBusy();
      renderDraftList();
      renderEditor();
      await loadDrafts();
      if (!host.isConnected) return;

      if (state.drafts.length) await selectDraft(state.drafts[0].id, { force: true, silent: true });
      if (GT.consumeIntent("new-draft")) newDraft();
    },
  });
})();
