/* ==========================================================================
   View: AI Assistant — conversations, chat, tool executions, confirmations.
   Endpoints: /api/conversations, /api/chat, /api/chat/confirm
   ========================================================================== */
(function () {
  "use strict";

  var GT = window.GT;
  var api = GT.api;
  var ui = GT.ui;
  var esc = ui.esc;
  var MAX_MESSAGE = 4000;

  var EXAMPLE_PROMPTS = [
    { icon: "users", title: "Add a lead to the CRM", text: "Add a new lead named Priya Nair from Nair Interiors, email priya@nairinteriors.example. She needs a website redesign." },
    { icon: "list", title: "Review new leads", text: "Show all my new leads." },
    { icon: "checkSquare", title: "Plan a follow-up task", text: "Create a high-priority task to follow up with Rahul tomorrow." },
    { icon: "chart", title: "Business snapshot", text: "How is the business doing? Give me a quick summary of leads and tasks." },
    { icon: "mail", title: "Draft an email reply", text: "Generate a professional reply to this email and save it as a draft.\n\nSubject: Website quotation\n\nHi, we need a quotation for a new company website. We would like design, development and SEO. Please share pricing and timeline — we need this urgently.\n\nRegards,\nPriya" },
    { icon: "search", title: "Check pending tasks", text: "List my pending tasks." },
  ];

  function isAiConfigured() {
    return !!(GT.state.aiStatus && GT.state.aiStatus.configured);
  }

  GT.registerView("assistant", {
    title: "AI Assistant",
    subtitle: "One agent with validated tools for CRM, tasks, email drafts and documents",
    render: async function (host, ctx) {
      await GT.ensureAiStatus();

      var state = {
        conversations: [],
        activeId: null,
        detail: null,
        pendingText: null,
        sending: false,
        chatError: null,
        confirmingId: null,
        actionErrors: {},
      };

      if (ctx.param) {
        if (/^\d+$/.test(ctx.param)) {
          state.activeId = Number(ctx.param);
        } else {
          history.replaceState(null, "", "#/assistant");
          ui.toast("That conversation address was not valid. Showing a new chat.", "warn");
        }
      }

      host.innerHTML =
        '<div class="assistant-shell">' +
          '<aside class="card conv-panel" aria-label="Conversations">' +
            '<div class="conv-head">' +
              '<span class="conv-head-title">Conversations</span>' +
              '<button type="button" class="icon-btn sm" id="newChatBtn" title="New chat" aria-label="Start a new chat">' + ui.icon("plus") + "</button>" +
            "</div>" +
            '<div class="conv-list" id="convList"><div class="conv-empty"><span class="spinner"></span></div></div>' +
          "</aside>" +
          '<section class="card chat-panel" aria-label="Chat with GT Agent">' +
            '<div class="chat-head" id="chatHead"></div>' +
            '<div class="chat-scroll" id="chatScroll" aria-live="polite"></div>' +
            '<div class="chat-composer">' +
              '<div class="composer-row">' +
                '<textarea id="composer" class="composer-input" rows="1" maxlength="' + MAX_MESSAGE + '" placeholder="Message GT Agent… e.g. “Add a lead named Rahul from ABC Constructions”" aria-label="Message GT Agent"></textarea>' +
                '<button type="button" class="send-btn" id="sendBtn" title="Send message" aria-label="Send message">' + ui.icon("send") + "</button>" +
              "</div>" +
              '<div class="composer-hint"><span id="composerHint">Enter to send · Shift+Enter for a new line</span><span id="composerCount" class="char-count">0 / ' + MAX_MESSAGE + "</span></div>" +
            "</div>" +
          "</section>" +
        "</div>";

      var convList = host.querySelector("#convList");
      var chatHead = host.querySelector("#chatHead");
      var chatScroll = host.querySelector("#chatScroll");
      var composer = host.querySelector("#composer");
      var sendBtn = host.querySelector("#sendBtn");
      var composerHint = host.querySelector("#composerHint");
      var composerCount = host.querySelector("#composerCount");
      var newChatBtn = host.querySelector("#newChatBtn");

      /* ----------------------------- rendering --------------------------- */

      function scrollToBottom() {
        chatScroll.scrollTop = chatScroll.scrollHeight;
      }

      function aiNoticeHtml() {
        var ai = GT.state.aiStatus || {};
        return (
          '<div class="banner banner-warn" role="status">' + ui.icon("key") +
            '<div class="banner-body"><div class="banner-title">AI provider not configured</div>' +
            '<div class="banner-text">' + esc(ai.message || "Add AI_API_KEY to .env and restart the server to enable the agent.") + "</div>" +
            '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>" +
          "</div></div>"
        );
      }

      function errorBannerHtml(err) {
        var isConfig = err.code === "ai_not_configured";
        return (
          '<div class="banner banner-danger" role="alert">' + ui.icon(isConfig ? "key" : "alertTriangle") +
            '<div class="banner-body"><div class="banner-title">' + (isConfig ? "AI provider is not configured" : "The agent could not complete that request") + "</div>" +
            '<div class="banner-text">' + esc(err.message) + "</div>" +
            (isConfig ? '<div class="banner-actions"><a class="btn btn-secondary btn-sm" href="#/settings">' + ui.icon("settings") + "Open Settings</a></div>" : "") +
          "</div></div>"
        );
      }

      function welcomeHtml() {
        return (
          '<div class="welcome">' +
            '<div class="welcome-orb">' + ui.icon("sparkles") + "</div>" +
            "<h3>What should we get done?</h3>" +
            "<p>I'm your GT Automate agent. I work on your real CRM, tasks, email drafts and documents through a fixed set of validated tools — and I always ask before deleting anything.</p>" +
            '<div class="example-prompts">' +
              EXAMPLE_PROMPTS.map(function (p, index) {
                return (
                  '<button type="button" class="prompt-card" data-prompt="' + index + '">' +
                    '<span class="prompt-ico">' + ui.icon(p.icon) + "</span>" +
                    "<span style=\"min-width:0\"><b>" + esc(p.title) + "</b><span>" + esc(ui.truncate(p.text.replace(/\s+/g, " "), 74)) + "</span></span>" +
                  "</button>"
                );
              }).join("") +
            "</div>" +
            '<div class="welcome-foot">' +
              '<span class="badge badge-accent">' + ui.icon("shieldCheck") + "Human approval for deletions</span>" +
              '<span class="badge badge-neutral">' + ui.icon("lock") + "Allowlisted tools only</span>" +
              '<span class="badge badge-neutral">' + ui.icon("activity") + "Every action logged</span>" +
            "</div>" +
          "</div>"
        );
      }

      function typingHtml() {
        return (
          '<div class="msg assistant"><div class="msg-avatar">' + ui.icon("bot") + "</div>" +
            '<div class="msg-content"><div class="bubble"><span class="typing"><i></i><i></i><i></i></span> ' +
            '<span class="dim" style="font-size:12.5px">GT Agent is working…</span></div></div></div>'
        );
      }

      function userBubbleHtml(text, timeIso) {
        return (
          '<div class="msg user"><div class="msg-avatar">' + ui.icon("user") + "</div>" +
            '<div class="msg-content"><div class="bubble">' + esc(text) + "</div>" +
            (timeIso ? '<div class="msg-time" title="' + esc(ui.fmtDateTime(timeIso)) + '">' + esc(ui.fmtTime(timeIso)) + "</div>" : "") +
          "</div></div>"
        );
      }

      function toolChipHtml(ex) {
        var status = ex.status || "error";
        var desc = status === "error" ? (ex.error || "Failed") : (ex.summary || "");
        var detail = "";
        if (ex.error) detail += '<div style="color:#fca5a5">' + esc(ex.error) + "</div>";
        if (ex.summary && ex.summary !== ex.error) detail += "<div>" + esc(ex.summary) + "</div>";
        if (ex.arguments !== null && ex.arguments !== undefined) {
          detail += "<pre>" + esc(ui.safeJson(ex.arguments)) + "</pre>";
        }
        detail += '<div class="dim" style="font-size:11.5px;margin-top:6px">' + esc(ui.toolLabel(ex.tool)) + " · duration " + esc(ui.fmtDuration(ex.duration_ms)) + "</div>";
        return (
          '<details class="tool-chip st-' + esc(status) + '">' +
            "<summary>" +
              '<span class="tool-name">' + esc(ex.tool || "tool") + "</span>" +
              '<span class="tool-status">' + esc(ui.statusLabel(status)) + "</span>" +
              '<span class="tool-summary">' + esc(desc) + "</span>" +
            "</summary>" +
            '<div class="tool-detail">' + detail + "</div>" +
          "</details>"
        );
      }

      function confirmationHtml(pending, action) {
        var id = pending.id;
        var status = action ? action.status : "pending";
        var error = state.actionErrors[id];
        if (status === "pending") {
          var busy = state.confirmingId === id;
          var disabled = state.confirmingId ? " disabled" : "";
          return (
            '<div class="confirm-card" data-card="' + esc(id) + '">' +
              '<div class="confirm-head">' + ui.icon("alertTriangle") + "Confirmation required</div>" +
              '<div class="confirm-desc">' + esc(pending.description) + "</div>" +
              '<div class="confirm-note">This destructive action has not run yet. Confirm to delete the record, or cancel to keep it.</div>' +
              '<div class="confirm-actions">' +
                '<button type="button" class="btn btn-danger-solid btn-sm" data-confirm-action="' + esc(id) + '" data-decision="true"' + disabled + ">" +
                  (busy ? '<span class="spinner"></span>Working…' : ui.icon("trash") + "Confirm deletion") +
                "</button>" +
                '<button type="button" class="btn btn-secondary btn-sm" data-confirm-action="' + esc(id) + '" data-decision="false"' + disabled + ">Cancel</button>" +
              "</div>" +
              (error ? '<div class="confirm-error">' + esc(error) + "</div>" : "") +
            "</div>"
          );
        }
        var confirmed = status === "confirmed";
        return (
          '<div class="confirm-card resolved" data-card="' + esc(id) + '">' +
            '<div class="confirm-head">' + ui.icon(confirmed ? "checkCircle" : "xCircle") + (confirmed ? "Confirmed — action executed" : "Cancelled — nothing was deleted") + "</div>" +
            '<div class="confirm-desc">' + esc(pending.description) + "</div>" +
            (error ? '<div class="confirm-error">' + esc(error) + "</div>" : "") +
          "</div>"
        );
      }

      function messageHtml(m, actionsById) {
        var meta = m.meta || {};
        var isUser = m.role === "user";
        var extras = "";
        if (!isUser) {
          var chips = (meta.tool_executions || []).map(toolChipHtml).join("");
          var cards = (meta.pending_confirmations || []).map(function (p) {
            return confirmationHtml(p, actionsById[p.id] || null);
          }).join("");
          if (chips || cards) extras = '<div class="msg-tools">' + chips + cards + "</div>";
        }
        return (
          '<div class="msg ' + (isUser ? "user" : "assistant") + '">' +
            '<div class="msg-avatar">' + (isUser ? ui.icon("user") : ui.icon("bot")) + "</div>" +
            '<div class="msg-content">' +
              '<div class="bubble' + (isUser ? "" : " bubble-md") + '">' + (isUser ? esc(m.content) : ui.renderLite(m.content)) + "</div>" +
              extras +
              '<div class="msg-time" title="' + esc(ui.fmtDateTime(m.created_at)) + '">' + esc(ui.fmtTime(m.created_at)) + "</div>" +
            "</div>" +
          "</div>"
        );
      }

      function renderMessages() {
        var parts = [];
        if (state.detail) {
          var actionsById = {};
          (state.detail.pending_actions || []).forEach(function (a) { actionsById[a.id] = a; });
          if (!isAiConfigured()) parts.push(aiNoticeHtml());
          (state.detail.messages || []).forEach(function (m) { parts.push(messageHtml(m, actionsById)); });
          if (state.pendingText) parts.push(userBubbleHtml(state.pendingText, null));
          if (state.sending) parts.push(typingHtml());
          if (state.chatError) parts.push(errorBannerHtml(state.chatError));
          chatScroll.innerHTML = parts.join("");
        } else if (state.pendingText || state.sending) {
          if (!isAiConfigured()) parts.push(aiNoticeHtml());
          if (state.pendingText) parts.push(userBubbleHtml(state.pendingText, null));
          parts.push(typingHtml());
          if (state.chatError) parts.push(errorBannerHtml(state.chatError));
          chatScroll.innerHTML = parts.join("");
        } else {
          if (!isAiConfigured()) parts.push(aiNoticeHtml());
          if (state.chatError) parts.push(errorBannerHtml(state.chatError));
          parts.push(welcomeHtml());
          chatScroll.innerHTML = parts.join("");
        }

        chatScroll.querySelectorAll("[data-prompt]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var prompt = EXAMPLE_PROMPTS[Number(btn.getAttribute("data-prompt"))];
            if (prompt) sendMessage(prompt.text);
          });
        });
        chatScroll.querySelectorAll("[data-confirm-action]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            resolveAction(btn.getAttribute("data-confirm-action"), btn.getAttribute("data-decision") === "true");
          });
        });
        scrollToBottom();
      }

      function renderChatHead() {
        if (state.detail) {
          var conv = state.detail.conversation;
          chatHead.innerHTML =
            '<div class="chat-head-title"><span class="agent-avatar">' + ui.icon("bot") + '</span><span class="truncate" title="' + esc(conv.title) + '">' + esc(conv.title) + "</span></div>" +
            '<span class="badge badge-neutral nowrap">' + esc(conv.message_count) + (conv.message_count === 1 ? " message" : " messages") + "</span>";
        } else {
          chatHead.innerHTML =
            '<div class="chat-head-title"><span class="agent-avatar">' + ui.icon("bot") + "</span><span>GT Agent</span></div>" +
            (isAiConfigured()
              ? '<span class="badge badge-success nowrap"><span class="dot"></span>AI ready</span>'
              : '<span class="badge badge-warn nowrap">' + ui.icon("key") + "AI not configured</span>");
        }
        composerHint.textContent = isAiConfigured()
          ? "Enter to send · Shift+Enter for a new line"
          : "AI provider not configured — sending will return a clear error until AI_API_KEY is set in .env.";
      }

      function renderConvList() {
        if (!state.conversations.length) {
          convList.innerHTML = '<div class="conv-empty">No conversations yet.<br>Start one with the message box →</div>';
          return;
        }
        convList.innerHTML = state.conversations.map(function (c) {
          var active = c.id === state.activeId;
          return (
            '<div class="conv-item' + (active ? " active" : "") + '" data-conv="' + esc(c.id) + '">' +
              '<button type="button" class="conv-item-main" data-conv-open="' + esc(c.id) + '" title="' + esc(c.title) + '">' +
                '<div class="conv-title">' + esc(c.title) + "</div>" +
                '<div class="conv-meta">' + esc(c.message_count) + (c.message_count === 1 ? " message" : " messages") + " · " + esc(ui.timeAgo(c.updated_at)) + "</div>" +
              "</button>" +
              '<button type="button" class="icon-btn sm ghost conv-del danger" data-conv-del="' + esc(c.id) + '" title="Delete conversation" aria-label="Delete conversation: ' + esc(c.title) + '">' + ui.icon("trash") + "</button>" +
            "</div>"
          );
        }).join("");
        convList.querySelectorAll("[data-conv-open]").forEach(function (btn) {
          btn.addEventListener("click", function () { selectConversation(Number(btn.getAttribute("data-conv-open"))); });
        });
        convList.querySelectorAll("[data-conv-del]").forEach(function (btn) {
          btn.addEventListener("click", function (event) {
            event.stopPropagation();
            deleteConversation(Number(btn.getAttribute("data-conv-del")));
          });
        });
      }

      function renderComposer() {
        var len = composer.value.length;
        composerCount.textContent = len + " / " + MAX_MESSAGE;
        composerCount.classList.toggle("over", len > MAX_MESSAGE);
        composer.style.height = "auto";
        composer.style.height = Math.min(composer.scrollHeight, 170) + "px";
      }

      function focusComposer() {
        if (window.matchMedia && window.matchMedia("(max-width: 920px)").matches) return;
        composer.focus({ preventScroll: true });
      }

      /* ----------------------------- data loading ------------------------- */

      async function loadConversations() {
        try {
          var data = await api.get("/api/conversations");
          if (!host.isConnected) return;
          state.conversations = data.conversations || [];
          renderConvList();
        } catch (err) {
          if (!host.isConnected) return;
          convList.innerHTML = '<div class="conv-empty">Could not load conversations.<br>' + esc(err.message) + "</div>";
        }
      }

      async function loadConversation(id, opts) {
        var options = opts || {};
        if (!options.silent) {
          chatScroll.innerHTML = '<div class="loading-block"><span class="spinner lg"></span><span>Loading conversation…</span></div>';
        }
        try {
          var data = await api.get("/api/conversations/" + id);
          if (!host.isConnected) return;
          state.activeId = data.conversation.id;
          state.detail = data;
          state.sending = false;
          state.pendingText = null;
          if (!options.keepError) state.chatError = null;
          renderChatHead();
          renderMessages();
          renderConvList();
        } catch (err) {
          if (!host.isConnected) return;
          state.sending = false;
          state.pendingText = null;
          if (err.status === 404) {
            state.activeId = null;
            state.detail = null;
            history.replaceState(null, "", "#/assistant");
            state.chatError = { code: err.code, message: "That conversation was not found — it may have been deleted. Showing a new chat instead." };
          } else {
            state.chatError = { code: err.code, message: err.message };
          }
          renderChatHead();
          renderMessages();
          renderConvList();
        }
      }

      /* ----------------------------- actions ------------------------------ */

      function newChat() {
        if (state.sending) {
          ui.toast("Please wait for the current reply to finish.", "warn");
          return;
        }
        state.activeId = null;
        state.detail = null;
        state.chatError = null;
        state.pendingText = null;
        state.actionErrors = {};
        history.replaceState(null, "", "#/assistant");
        renderChatHead();
        renderMessages();
        renderConvList();
        focusComposer();
      }

      function selectConversation(id) {
        if (state.sending) {
          ui.toast("Please wait for the current reply to finish before switching conversations.", "warn");
          return;
        }
        if (id === state.activeId) return;
        state.chatError = null;
        state.actionErrors = {};
        state.activeId = id;
        history.replaceState(null, "", "#/assistant/" + id);
        renderConvList();
        loadConversation(id);
      }

      async function deleteConversation(id) {
        if (state.sending) {
          ui.toast("Please wait for the current reply to finish.", "warn");
          return;
        }
        var conv = state.conversations.find(function (c) { return c.id === id; });
        var ok = await ui.confirmDialog({
          title: "Delete this conversation?",
          html: "The saved chat <strong>“" + esc(conv ? conv.title : "Conversation #" + id) + "”</strong> will be removed. Leads, tasks, drafts and Activity History created from it are kept.",
          confirmLabel: "Delete conversation",
        });
        if (!ok) return;
        try {
          await api.del("/api/conversations/" + id);
          ui.toast("Conversation deleted.", "success");
          if (state.activeId === id) {
            state.activeId = null;
            state.detail = null;
            state.chatError = null;
            history.replaceState(null, "", "#/assistant");
            renderChatHead();
            renderMessages();
          }
          await loadConversations();
        } catch (err) {
          ui.toast(err.message, "error");
        }
      }

      async function resolveAction(actionId, decision) {
        if (state.confirmingId) return;
        state.confirmingId = actionId;
        delete state.actionErrors[actionId];
        renderMessages();
        try {
          var result = await api.post("/api/chat/confirm", { action_id: actionId, confirm: decision });
          state.confirmingId = null;
          ui.toast(result.message || (decision ? "Action completed." : "Action cancelled."), decision ? "success" : "info");
        } catch (err) {
          state.confirmingId = null;
          state.actionErrors[actionId] = err.message;
          ui.toast(err.message, "error");
        }
        if (!host.isConnected) return;
        if (state.activeId) await loadConversation(state.activeId, { silent: true, keepError: true });
        await loadConversations();
        focusComposer();
      }

      async function sendMessage(textOverride) {
        if (state.sending) return;
        var text = (textOverride !== undefined ? textOverride : composer.value).trim();
        if (!text) {
          composer.focus();
          return;
        }
        if (text.length > MAX_MESSAGE) {
          ui.toast("Messages can be at most " + MAX_MESSAGE + " characters.", "warn");
          return;
        }
        state.sending = true;
        state.pendingText = text;
        state.chatError = null;
        composer.value = "";
        renderComposer();
        renderMessages();

        var payload = { message: text };
        if (state.activeId) payload.conversation_id = state.activeId;

        try {
          var data = await api.post("/api/chat", payload);
          if (!host.isConnected) return;
          var cid = data.conversation_id;
          state.activeId = cid;
          history.replaceState(null, "", "#/assistant/" + cid);
          if (data.pending_confirmations && data.pending_confirmations.length) {
            ui.toast("The agent needs your confirmation before deleting anything.", "warn");
          }
          await loadConversation(cid, { silent: true });
          await loadConversations();
        } catch (err) {
          if (!host.isConnected) return;
          state.sending = false;
          state.pendingText = null;
          state.chatError = { code: err.code, message: err.message };
          if (err.code === "ai_not_configured") {
            GT.refreshAiStatus().then(function () {
              if (!host.isConnected) return;
              renderChatHead();
            }).catch(function () {});
          }
          var failedCid = err.details && err.details.conversation_id;
          if (failedCid) {
            state.activeId = failedCid;
            history.replaceState(null, "", "#/assistant/" + failedCid);
            await loadConversation(failedCid, { silent: true, keepError: true });
            await loadConversations();
          } else {
            renderMessages();
          }
        } finally {
          if (host.isConnected) focusComposer();
        }
      }

      /* ----------------------------- events ------------------------------- */

      newChatBtn.addEventListener("click", newChat);

      composer.addEventListener("input", renderComposer);
      composer.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
          event.preventDefault();
          sendMessage();
        }
      });
      sendBtn.addEventListener("click", function () { sendMessage(); });

      /* ----------------------------- initial ------------------------------ */

      renderChatHead();
      renderConvList();
      renderMessages();
      renderComposer();

      var prefill = GT.consumePrompt();
      if (prefill) {
        composer.value = prefill;
        renderComposer();
      }

      await Promise.all([
        loadConversations(),
        state.activeId ? loadConversation(state.activeId) : Promise.resolve(),
      ]);

      if (!host.isConnected) return;
      focusComposer();
    },
  });
})();
