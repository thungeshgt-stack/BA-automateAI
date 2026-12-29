/* ==========================================================================
   View: Documents — upload PDF/TXT/MD, extract text, find key dates & amounts,
   optional AI summary. Endpoints: /api/documents
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;

  var MAX_BYTES = 10 * 1024 * 1024;
  var ALLOWED = [".pdf", ".txt", ".md"];

  GT.registerView("documents", {
    title: "Documents",
    subtitle: "Upload contracts, proposals or notes — text, key dates and amounts are extracted locally; AI summary is optional",
    render: async function (host) {
      await GT.ensureAiStatus();

      var state = {
        documents: [],
        activeId: null,
        detail: null,
        detailLoading: false,
        uploading: false,
        uploadError: null,
        summarizing: false,
        detailError: null,
        libraryError: null,
        seq: 0,
      };

      host.innerHTML =
        '<div class="note-strip">' + ui.icon("shield") +
          "<span><b>Processed locally.</b> Files stay on this machine (PDF, TXT or MD, up to 10 MB). Text extraction, key-date detection and key-amount detection work without an AI key. The AI summary uses your configured provider and is the only step that sends the document text out.</span>" +
        "</div>" +
        '<div class="doc-layout">' +
          '<div class="stack">' +
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("upload") + "Upload</div>" +
                '<div class="card-sub">Add a document to your library</div></div></div>' +
              '<div class="card-body">' +
                '<input type="file" id="docFileInput" accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown" class="sr-only" tabindex="-1">' +
                '<button type="button" class="upload-zone" id="uploadZone">' +
                  '<span class="up-ico">' + ui.icon("upload") + "</span>" +
                  "<b>Drop a file here or click to browse</b>" +
                  "<span>PDF, TXT or MD · up to 10 MB</span>" +
                "</button>" +
                '<div id="uploadError" style="margin-top:10px"></div>' +
              "</div>" +
            "</section>" +
            '<section class="card">' +
              '<div class="card-head"><div><div class="card-title">' + ui.icon("folder") + 'Library <span class="badge badge-neutral" id="docCount">0</span></div>' +
                '<div class="card-sub">Saved documents</div></div></div>' +
              '<div class="card-body"><div class="doc-list" id="docList"></div></div>' +
            "</section>" +
          "</div>" +
          '<section class="card" id="docDetailCard" aria-live="polite"><div id="docDetail"></div></section>' +
        "</div>";

      var fileInput = host.querySelector("#docFileInput");
      var uploadZone = host.querySelector("#uploadZone");
      var uploadError = host.querySelector("#uploadError");
      var docCount = host.querySelector("#docCount");
      var docList = host.querySelector("#docList");
      var docDetail = host.querySelector("#docDetail");

      /* ----------------------------- rendering --------------------------- */

      function renderUploadError() {
        if (!state.uploadError) { uploadError.innerHTML = ""; return; }
        uploadError.innerHTML =
          '<div class="banner banner-danger" role="alert">' + ui.icon("alertTriangle") +
            '<div class="banner-body"><div class="banner-text">' + esc(state.uploadError) + "</div></div>" +
          "</div>";
      }

      function renderList() {
        docCount.textContent = String(state.documents.length);
        if (state.libraryError) {
          docList.innerHTML = ui.errorBanner({ message: state.libraryError }) +
            '<div style="margin-top:8px"><button type="button" class="btn btn-secondary btn-sm" id="retryDocs">' + ui.icon("refresh") + "Try again</button></div>";
          var retry = docList.querySelector("#retryDocs");
          if (retry) retry.addEventListener("click", loadDocuments);
          return;
        }
        if (!state.documents.length) {
          docList.innerHTML = '<div class="cta-empty"><p class="dim" style="font-size:13px">No documents yet. Upload a PDF, TXT or MD file to extract its text, key dates and amounts.</p></div>';
          return;
        }
        docList.innerHTML = state.documents.map(function (d) {
          var active = d.id === state.activeId;
          var typeLabel = d.file_type === "pdf" ? "PDF" : "TXT";
          return (
            '<button type="button" class="doc-item' + (active ? " active" : "") + '" data-doc-open="' + esc(d.id) + '" title="' + esc(d.filename) + '">' +
              '<span class="doc-ico ' + esc(d.file_type) + '">' + typeLabel + "</span>" +
              '<span style="min-width:0;flex:1">' +
                '<span class="cell-title truncate" style="display:block">' + esc(d.filename) + "</span>" +
                '<span class="doc-meta-row">' +
                  "<span>" + esc(ui.fmtBytes(d.size_bytes)) + "</span>" +
                  "<span>·</span>" +
                  "<span>" + esc(ui.timeAgo(d.created_at)) + "</span>" +
                  (d.analysis_status === "summarized" ? '<span class="badge badge-violet">' + ui.icon("sparkles") + "Summarized</span>" : '<span class="badge badge-neutral">Extracted</span>') +
                "</span>" +
              "</span>" +
            "</button>"
          );
        }).join("");
        docList.querySelectorAll("[data-doc-open]").forEach(function (btn) {
          btn.addEventListener("click", function () { selectDocument(Number(btn.getAttribute("data-doc-open"))); });
        });
      }

      function keyListHtml(items, emptyText) {
        if (!items || !items.length) return '<p class="dim" style="font-size:12.5px">' + esc(emptyText) + "</p>";
        return '<div class="key-list">' + items.map(function (it) {
          return '<div class="key-item"><span class="key-value">' + esc(it.value) + '</span><span class="key-context" title="' + esc(it.context) + '">' + esc(it.context) + "</span></div>";
        }).join("") + "</div>";
      }

      function renderDetail() {
        if (state.detailLoading) {
          docDetail.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Opening document…</span></div>';
          return;
        }
        var err = state.detailError;
        if (err && !state.detail) {
          docDetail.innerHTML = '<div class="card-body">' +
            '<div class="banner banner-danger" role="alert">' + ui.icon(err.code === "ai_not_configured" ? "key" : "alertTriangle") +
              '<div class="banner-body"><div class="banner-title">' + (err.code === "ai_not_configured" ? "AI provider is not configured" : "Could not open document") + "</div>" +
              '<div class="banner-text">' + esc(err.message) + "</div>" +
              (err.code === "ai_not_configured" ? '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>" : "") +
            "</div></div></div>";
          return;
        }
        var d = state.detail;
        if (!d) {
          docDetail.innerHTML = '<div class="card-body">' +
            ui.emptyState({
              icon: "fileText",
              title: "No document selected",
              text: "Pick a document from the library to see its extracted text, key dates, key amounts and AI summary — or upload a new one.",
            }) + "</div>";
          return;
        }

        var aiReady = !!(GT.state.aiStatus && GT.state.aiStatus.configured);
        var summarized = d.analysis_status === "summarized" && d.summary;
        var typeLabel = d.file_type === "pdf" ? "PDF" : "TXT/Text";

        var html =
          '<div class="card-head">' +
            '<div style="min-width:0">' +
              '<div class="card-title" style="overflow-wrap:anywhere">' + ui.icon("fileText") + " " + esc(d.filename) + "</div>" +
              '<div class="doc-meta-row">' +
                '<span class="badge badge-neutral">' + esc(typeLabel) + "</span>" +
                "<span>" + esc(ui.fmtBytes(d.size_bytes)) + "</span>" +
                "<span>·</span>" +
                "<span>Document #" + esc(d.id) + " · uploaded " + esc(ui.fmtDateTime(d.created_at)) + "</span>" +
                (summarized ? '<span class="badge badge-violet">' + ui.icon("sparkles") + "Summarized</span>" : '<span class="badge badge-neutral"><span class="dot"></span>Text extracted</span>') +
              "</div>" +
            "</div>" +
            '<div class="row-wrap">' +
              '<button type="button" class="btn btn-primary btn-sm" id="summarizeBtn"' + (state.summarizing ? " disabled" : "") + ">" +
                (state.summarizing ? '<span class="spinner"></span>Summarizing…' : ui.icon("sparkles") + (summarized ? "Re-summarize with AI" : "Summarize with AI")) +
              "</button>" +
              '<button type="button" class="btn btn-danger btn-sm" id="deleteDocBtn"' + (state.summarizing ? " disabled" : "") + ">" + ui.icon("trash") + "Delete</button>" +
            "</div>" +
          "</div>" +
          '<div class="card-body stack">';

        if (!aiReady && !summarized) {
          html += '<div class="banner banner-warn" role="status">' + ui.icon("key") +
            '<div class="banner-body"><div class="banner-text">AI summaries need a configured provider. Add <code>AI_API_KEY</code> in <code>.env</code> and restart, or summarize later — extraction below already works.</div>' +
            '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div></div>" +
          "</div>";
        }

        if (err) {
          html += '<div class="banner banner-danger" role="alert">' + ui.icon(err.code === "ai_not_configured" ? "key" : "alertTriangle") +
            '<div class="banner-body"><div class="banner-title">' + (err.code === "ai_not_configured" ? "AI summary needs a provider" : "That action could not be completed") + "</div>" +
            '<div class="banner-text">' + esc(err.message) + "</div>" +
            (err.code === "ai_not_configured" ? '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>" : "") +
          "</div></div>";
        }

        if (summarized) {
          html +=
            '<div><div class="doc-section-title">' + ui.icon("sparkles") + "AI summary</div>" +
              '<div class="summary-box markdown-lite">' + ui.renderLite(d.summary) + "</div></div>";
        } else {
          html +=
            '<div><div class="doc-section-title">' + ui.icon("sparkles") + "AI summary</div>" +
              '<p class="dim" style="font-size:12.5px">' + (aiReady ? "No summary yet. Click “Summarize with AI” to create one." : "Not generated — requires a configured AI provider.") + "</p></div>";
        }

        html +=
          '<div class="grid grid-2">' +
            '<div><div class="doc-section-title">' + ui.icon("calendar") + "Key dates</div>" +
              keyListHtml(d.key_dates, "No dates detected in the extracted text.") + "</div>" +
            '<div><div class="doc-section-title">' + ui.icon("chart") + "Key amounts</div>" +
              keyListHtml(d.key_amounts, "No amounts detected in the extracted text.") + "</div>" +
          "</div>" +
          '<div><div class="doc-section-title">' + ui.icon("fileText") + 'Extracted text <span class="badge badge-neutral" style="text-transform:none;letter-spacing:0">' + (d.extracted_text || "").length + " characters</span></div>" +
            '<pre class="extracted-text">' + esc(d.extracted_text || "") + "</pre></div>" +
          "</div>";

        docDetail.innerHTML = html;

        var sumBtn = docDetail.querySelector("#summarizeBtn");
        if (sumBtn) sumBtn.addEventListener("click", summarizeDocument);
        var delBtn = docDetail.querySelector("#deleteDocBtn");
        if (delBtn) delBtn.addEventListener("click", deleteDocument);
      }

      /* ----------------------------- data -------------------------------- */

      async function loadDocuments() {
        var seq = ++state.seq;
        try {
          var data = await api.get("/api/documents");
          if (seq !== state.seq || !host.isConnected) return;
          state.libraryError = null;
          state.documents = data.documents || [];
          if (state.activeId && !state.documents.some(function (d) { return d.id === state.activeId; })) {
            state.activeId = null;
            state.detail = null;
          }
          renderList();
        } catch (err) {
          if (seq !== state.seq || !host.isConnected) return;
          state.libraryError = err.message;
          renderList();
        }
      }

      async function selectDocument(id) {
        if (state.summarizing) {
          ui.toast("Please wait for the summary to finish.", "warn");
          return;
        }
        state.activeId = id;
        state.detail = null;
        state.detailError = null;
        state.detailLoading = true;
        renderList();
        renderDetail();
        try {
          var data = await api.get("/api/documents/" + id);
          if (!host.isConnected) return;
          if (state.activeId !== id) return;
          state.detailLoading = false;
          state.detail = data.document;
          renderDetail();
        } catch (err) {
          if (!host.isConnected || state.activeId !== id) return;
          state.detailLoading = false;
          if (err.status === 404) {
            ui.toast("That document no longer exists — refreshing the library.", "warn");
            state.activeId = null;
            state.detail = null;
            renderDetail();
            await loadDocuments();
            return;
          }
          state.detailError = { code: err.code, message: err.message };
          renderDetail();
        }
      }

      async function uploadFile(file) {
        if (state.uploading) return;
        state.uploadError = null;
        renderUploadError();
        if (!file) return;

        var name = String(file.name || "");
        var lower = name.toLowerCase();
        var okExt = ALLOWED.some(function (ext) { return lower.endsWith(ext); });
        if (!okExt) {
          state.uploadError = "Unsupported file type. Upload a PDF, TXT or MD file.";
          renderUploadError();
          return;
        }
        if (file.size === 0) {
          state.uploadError = "The selected file is empty.";
          renderUploadError();
          return;
        }
        if (file.size > MAX_BYTES) {
          state.uploadError = "File is too large (" + ui.fmtBytes(file.size) + "). Maximum size is 10 MB.";
          renderUploadError();
          return;
        }

        state.uploading = true;
        uploadZone.classList.add("busy");
        uploadZone.setAttribute("aria-busy", "true");
        var fd = new FormData();
        fd.append("file", file, name);
        try {
          var data = await api.upload("/api/documents", fd);
          if (!host.isConnected) return;
          state.uploading = false;
          uploadZone.classList.remove("busy");
          uploadZone.removeAttribute("aria-busy");
          fileInput.value = "";
          ui.toast("Uploaded “" + data.document.filename + "” — text extracted.", "success");
          await loadDocuments();
          await selectDocument(data.document.id);
        } catch (err) {
          if (!host.isConnected) return;
          state.uploading = false;
          uploadZone.classList.remove("busy");
          uploadZone.removeAttribute("aria-busy");
          fileInput.value = "";
          state.uploadError = err.code === "payload_too_large" ? "The file is too large — maximum size is 10 MB." : err.message;
          renderUploadError();
        }
      }

      async function summarizeDocument() {
        if (state.summarizing || !state.detail) return;
        var id = state.detail.id;
        state.summarizing = true;
        state.detailError = null;
        renderDetail();
        try {
          var data = await api.post("/api/documents/" + id + "/summarize");
          if (!host.isConnected) return;
          state.summarizing = false;
          if (state.activeId === id) state.detail = data.document;
          ui.toast("Summary saved for “" + data.document.filename + "”.", "success");
          renderDetail();
          await loadDocuments();
        } catch (err) {
          if (!host.isConnected) return;
          state.summarizing = false;
          state.detailError = { code: err.code, message: err.message };
          if (err.code === "ai_not_configured") {
            try { await GT.refreshAiStatus(); } catch (e) { /* sidebar pill only */ }
          }
          if (err.code === "not_found") {
            state.activeId = null;
            state.detail = null;
            ui.toast(err.message, "error");
            renderDetail();
            await loadDocuments();
            return;
          }
          renderDetail();
        }
      }

      async function deleteDocument() {
        if (!state.detail || state.summarizing) return;
        var d = state.detail;
        var ok = await ui.confirmDialog({
          title: "Delete this document?",
          html: "<strong>" + esc(d.filename) + "</strong> and its extracted text and summary will be permanently removed from the library. This cannot be undone.",
          confirmLabel: "Delete document",
        });
        if (!ok) return;
        try {
          await api.del("/api/documents/" + d.id);
          ui.toast("Deleted “" + d.filename + "”.", "success");
          state.activeId = null;
          state.detail = null;
          state.detailError = null;
          renderDetail();
          await loadDocuments();
          if (state.documents.length) await selectDocument(state.documents[0].id);
        } catch (err) {
          ui.toast(err.message, "error");
          if (err.status === 404) {
            state.activeId = null;
            state.detail = null;
            renderDetail();
            await loadDocuments();
          }
        }
      }

      /* ----------------------------- events ------------------------------ */

      uploadZone.addEventListener("click", function () {
        if (state.uploading) return;
        fileInput.click();
      });
      fileInput.addEventListener("change", function () {
        var file = fileInput.files && fileInput.files[0];
        if (file) uploadFile(file);
      });

      ["dragenter", "dragover"].forEach(function (evt) {
        uploadZone.addEventListener(evt, function (event) {
          event.preventDefault();
          event.stopPropagation();
          if (!state.uploading) uploadZone.classList.add("dragover");
        });
      });
      ["dragleave", "dragend"].forEach(function (evt) {
        uploadZone.addEventListener(evt, function (event) {
          event.preventDefault();
          uploadZone.classList.remove("dragover");
        });
      });
      uploadZone.addEventListener("drop", function (event) {
        event.preventDefault();
        event.stopPropagation();
        uploadZone.classList.remove("dragover");
        var files = event.dataTransfer && event.dataTransfer.files;
        if (files && files.length) uploadFile(files[0]);
      });

      /* ----------------------------- initial ----------------------------- */

      renderUploadError();
      renderList();
      renderDetail();
      await loadDocuments();
      if (!host.isConnected) return;
      if (state.documents.length) await selectDocument(state.documents[0].id);
    },
  });
})();
