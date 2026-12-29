# GT Automate AI

A working MVP for a small-business automation workspace: **one controlled AI agent** plus a CRM, task manager, email reply assistant, document extractor, live dashboard and activity history — all backed by a real Flask + SQLite API.

The agent can only act through **13 allowlisted tools** with validated arguments. Every action is written to the database and recorded in Activity History. Deleting a lead or task always requires explicit confirmation and never runs silently inside the model loop.

---

## Feature status

| Area | Works without an API key? | Notes |
| --- | --- | --- |
| Overview dashboard | Yes | Live counts from SQLite: leads by status, tasks, drafts, documents, agent activity |
| CRM / Leads | Yes | Create, edit, inline status change, search, filter, delete with confirmation |
| Tasks | Yes | Priority, status, due dates (`today` / `tomorrow` / date), quick actions, filters |
| Email Assistant — rule-based analysis | Yes | Deterministic intent / urgency / sentiment detection |
| Email Assistant — manual drafts | Yes | Write, edit, copy and delete reply drafts |
| Documents | Yes (extraction) | Upload PDF / TXT / MD (≤ 10 MB), extract text, key dates and key amounts |
| Activity History | Yes | Instructions, tool executions, errors, filters by kind / status / tool |
| Settings | Yes | Read-only status, tool list, safety settings, connection test |
| AI Assistant (chat + tool calling) | **No — needs `AI_API_KEY`** | Shows a clear `AI provider is not configured` error until a key is added |
| Email Assistant — AI reply generation | **No — needs `AI_API_KEY`** | Generates and saves a draft (`source = ai`) |
| Documents — AI summary | **No — needs `AI_API_KEY`** | Summarizes the extracted document text |

No feature fakes an AI response. Without a key, AI endpoints return HTTP 503 with `error.code = "ai_not_configured"`.

---

## Quick start (Windows PowerShell)

Requirements: Python 3.11+ (verified on 3.13.13). No Node.js build step — the frontend is plain HTML/CSS/JS served by Flask.

```powershell
# from the project root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# create your local config (already present in this workspace; git-ignored)
Copy-Item .env.example .env

python run.py
```

Open <http://127.0.0.1:5000>.

On macOS / Linux the same steps are `python3 -m venv .venv && source .venv/bin/activate`, then `pip install -r requirements.txt`, `cp .env.example .env`, `python run.py`.

The database (`backend/data/gt_automate.db`) and tables are created automatically on first run. Uploaded files go to `uploads/`.

---

## Connect an AI provider

1. Get an API key. The default provider is **DeepSeek**: create a key at <https://platform.deepseek.com/api_keys>.
2. Open `.env` in the project root and paste it:

   ```env
   AI_PROVIDER=deepseek
   AI_API_KEY=sk-your-real-key-here
   ```

3. **Restart** `python run.py` (configuration is read at startup).
4. In the app, go to **Settings → Test connection**. You should see the model's reply and latency. The sidebar badge changes from “AI key not configured” to “AI ready · DeepSeek”, and the top bar shows the provider and model.

Never commit `.env` — it is listed in `.gitignore`. Keep keys out of the frontend and out of chat messages.

### Supported providers

| `AI_PROVIDER` | Base URL | Default model | Key required |
| --- | --- | --- | --- |
| `deepseek` (default) | `https://api.deepseek.com/v1` | `deepseek-chat` | Yes |
| `openai` | `https://api.openai.com/v1` | `gpt-4o-mini` | Yes |
| `openrouter` | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | Yes |
| `groq` | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | Yes |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` | Yes |
| `custom` | set `AI_BASE_URL` | set `AI_MODEL` | No (optional for local servers) |

Optional overrides in `.env`: `AI_MODEL`, `AI_BASE_URL`, `AI_TIMEOUT` (seconds, default 60), `UPLOAD_FOLDER`, `DATABASE_URL`, `HOST`, `PORT`, `SECRET_KEY`. Real environment variables take precedence over `.env`.

All providers are called through the OpenAI-compatible `/chat/completions` API with native function calling.

---

## What each screen does

- **Overview** — live snapshot: setup checklist for the AI key, total/open counts, pipeline by lead status, task priorities, quick actions (new lead, new task, ask the agent, draft an email), recent leads, open tasks and recent AI activity.
- **AI Assistant** — conversation list, chat with the agent, visible tool-call chips (arguments + results), confirmation cards for destructive actions, example prompts. Conversations persist; deleting a conversation keeps the records it created.
- **CRM / Leads** — status tabs with live counts, debounced search across name/company/email/requirements, inline status dropdown (saved immediately), create/edit modal with field-level errors, delete with confirmation.
- **Email Assistant** — paste an incoming email and subject, run rule-based analysis (intent, urgency, sentiment, suggested action, summary), generate an AI reply (tone, sender details, extra instructions) saved as a draft, or write/manual-edit drafts. Copy reply text into your own mail app. **Drafts only — no Gmail, inbox sync or sending.**
- **Tasks** — status tabs, priority filter, quick status buttons, complete/reopen checkbox, due-date chips (Today / Tomorrow / clear), overdue highlighting, create/edit/delete.
- **Documents** — drag-and-drop or click to upload a PDF, TXT or MD file. Shows extracted text, key dates and key amounts; “Summarize with AI” stores a summary on the document.
- **Activity History** — every instruction and tool execution with status, arguments, result, duration and a link back to the conversation. Filter by kind, status, tool and limit.
- **Settings** — read-only view of provider/model/base URL/key presence, AI status, connection test, supported providers, `.env` setup guide, safety summary (allowlisted tools, destructive tools) and storage/health info.

---

## How the agent works

```
User message ──▶ LLM (OpenAI-compatible, function calling)
                    │  tool_calls
                    ▼
             Allowlisted tool registry (backend/agent/tools.py)
                    │  validate arguments against JSON schema (types, enums, lengths, unknown keys rejected)
                    ▼
             Backend handler (same logic/DB models as the REST API)
                    │
                    ├─ destructive tool (delete_lead / delete_task)
                    │     └─▶ PendingAction created, returns confirmation_required
                    │         (model loop NEVER executes it)
                    │         POST /api/chat/confirm {action_id, confirm:true} → resolve_pending_action()
                    │
                    ▼
             Tool result returned to the model → final answer
                    │
                    ▼
             AgentActivity rows (instruction + each tool call) → Activity History
```

- Up to **6 tool rounds** per user message; tool output passed back to the model is truncated at 16,000 characters.
- The model receives a system prompt with today's date, the tool schemas and the safety rules.
- Tool handlers call the same validation/service layer as the REST endpoints, so a lead created by the agent is identical to one created from the CRM screen.

### Allowlisted tools (13)

| Tool | Purpose |
| --- | --- |
| `create_lead` | Add a lead (name required; optional email, company, requirements, status) |
| `list_leads` | List/search leads by status or text |
| `update_lead` | Change email, company, requirements and/or status of a lead (by `lead_id` or name) |
| `update_lead_status` | Change only a lead's status |
| `delete_lead` | **Destructive** — creates a pending confirmation |
| `create_task` | Add a task (title required; description, priority, status, due_date) |
| `list_tasks` | List tasks filtered by status or priority |
| `update_task` | Change a task's title, description, priority, status or due date (by `task_id`) |
| `delete_task` | **Destructive** — creates a pending confirmation |
| `analyze_email` | Rule-based email analysis (no LLM) |
| `generate_email_reply` | Generate an AI reply and save it as a draft |
| `list_email_drafts` | List saved drafts |
| `get_dashboard_stats` | Live business counts from the database |

There is no shell, file, SQL, code-execution or HTTP tool. The frontend never executes model-generated code.

---

## API reference

All JSON endpoints return the same envelope:

```json
{ "ok": true, "data": { } }
{ "ok": false, "error": { "code": "validation_error", "message": "name is required.", "field": "name" } }
```

Timestamps are UTC ISO-8601 (`...Z`); task `due_date` values are plain `YYYY-MM-DD`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/health` | Server, database and AI status |
| GET | `/api/meta` | App name + version |
| GET | `/api/dashboard` | Counts, pipeline, priorities, recent leads/tasks/activity |
| GET | `/api/settings` | AI config status, tools, safety and storage info |
| GET | `/api/ai/status` | Configured provider/model, missing fields, issue message |
| POST | `/api/ai/test` | One live LLM round-trip (503 without a key) |
| GET | `/api/activities?kind=&status=&tool=&limit=` | Activity History |
| GET | `/api/leads?status=&search=` | List leads |
| POST | `/api/leads` | Create lead (`name` required; `email`, `company`, `requirements`, `status`) |
| GET | `/api/leads/<id>` | Get lead |
| PATCH / PUT | `/api/leads/<id>` | Update lead |
| DELETE | `/api/leads/<id>` | Delete lead |
| GET | `/api/tasks?status=&priority=` | List tasks (Pending → In Progress → Completed) |
| POST | `/api/tasks` | Create task (`title` required; `description`, `priority`, `status`, `due_date` = ISO date, `today`, `tomorrow` or `null`) |
| GET | `/api/tasks/<id>` | Get task |
| PATCH / PUT | `/api/tasks/<id>` | Update task (`due_date: null` clears it) |
| DELETE | `/api/tasks/<id>` | Delete task |
| GET | `/api/emails?search=` | List drafts + available tones |
| POST | `/api/emails` | Save a manual draft (`body` required; `subject`, `tone`, `original_email`) |
| POST | `/api/emails/analyze` | Rule-based analysis of `email_text` (+ optional `subject`) |
| POST | `/api/emails/generate` | Generate an AI reply draft (`email_text`, `subject`, `tone`, `instructions`, `sender_name`, `sender_title`, `company`) |
| GET | `/api/emails/<id>` | Get draft |
| PATCH / PUT | `/api/emails/<id>` | Update draft (content fields only; `source` is read-only) |
| DELETE | `/api/emails/<id>` | Delete draft |
| GET | `/api/documents` | List documents (without extracted text) |
| POST | `/api/documents` | Upload (`multipart/form-data`, field `file`; pdf/txt/md, ≤ 10 MB) |
| GET | `/api/documents/<id>` | Document detail incl. `extracted_text`, `key_dates`, `key_amounts`, `summary` |
| POST | `/api/documents/<id>/summarize` | AI summary of extracted text (503 without a key) |
| DELETE | `/api/documents/<id>` | Delete document + stored file |
| POST | `/api/chat` | `{ "message": "...", "conversation_id": optional }` → agent reply, tool executions, pending confirmations |
| POST | `/api/chat/confirm` | `{ "action_id": n, "confirm": true \| false }` → execute or cancel a pending delete |
| GET | `/api/conversations` | List conversations |
| GET | `/api/conversations/<id>` | Messages + pending actions |
| DELETE | `/api/conversations/<id>` | Delete conversation (keeps created records and activity) |

Error codes in use include `validation_error` (400, with `field`), `not_found` (404), `bad_request` / `method_not_allowed` / `payload_too_large` (4xx HTTP errors), `already_resolved` / `invalid_action` / `tool_failed` (409 for pending-action problems), `ai_not_configured` (503), `ai_timeout` (504), `ai_auth_error` / `ai_rate_limited` (429) / `ai_bad_request` / `ai_unreachable` / `ai_bad_response` / `ai_provider_error` (502), `database_error` and `internal_error` (500).

Chat without an API key returns HTTP 503 `ai_not_configured`; the error's `details.conversation_id` lets the UI reopen the failed conversation.

---

## Project structure

```
.
├─ run.py                      # launcher (reads HOST / PORT / FLASK_DEBUG)
├─ requirements.txt
├─ .env.example                # template — copy to .env (git-ignored)
├─ backend/
│  ├─ app.py                   # Flask app factory, static SPA, error handlers
│  ├─ config.py                # env-based config (SQLite + uploads defaults)
│  ├─ api_utils.py             # ok() / error_response() envelope helpers
│  ├─ validation.py            # ValidationError + shared field checks
│  ├─ extensions.py            # SQLAlchemy instance
│  ├─ models/                  # models.py (all tables + to_dict), database.py (init)
│  ├─ routes/                  # leads, tasks, emails, documents, chat, dashboard (+ ai/settings/activities)
│  ├─ services/                # ai_service, email_analyzer, email_reply, document_service, analytics, validators
│  └─ agent/                   # tools.py (registry + handlers), orchestrator.py (loop, pending actions), prompts.py
├─ frontend/
│  ├─ index.html               # SPA shell + sidebar
│  ├─ css/style.css            # dark theme, responsive, reduced-motion support
│  └─ js/                      # api.js, ui.js, app.js (router), views/*.js (8 screens)
├─ tests/                      # pytest suite (fake LLM driver; no network or key needed)
├─ uploads/                    # uploaded documents (git-ignored except .gitkeep)
└─ backend/data/               # SQLite database (git-ignored)
```

### Data model

`Lead`, `Task`, `EmailDraft`, `Document`, `Conversation`, `Message`, `PendingAction`, `AgentActivity`. SQLite is the single source of truth: dashboard counts are SQL aggregate queries, not cached numbers.

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

**155 tests** cover leads, tasks, emails, documents, dashboard/activity, the AI service, the agent loop, destructive-action confirmation and security. The agent tests use a scripted fake LLM (`tests/helpers.py`) that emits real function calls, so the full loop — argument validation, backend execution, database writes, confirmation flow and activity logging — is exercised without a network connection or API key. Tests run against a temporary database and uploads folder; your real data is untouched.

Areas covered include: CRUD + validation errors, dashboard counts matching the database, persistence across requests, chat without a key returning `ai_not_configured`, tool execution creating real records, delete tools refusing to run unconfirmed, pending-action confirm/cancel, email analysis/generation, document extraction, and git hygiene (no `.env`, database or uploads tracked).

---

## Security and guardrails

- **Allowlisted tools only** — the model cannot call arbitrary endpoints or code.
- **Strict argument validation** — JSON-schema checks (types, enums, length limits, `additionalProperties: false`); unknown request fields are rejected.
- **Destructive actions require confirmation** — `delete_lead` and `delete_task` only prepare a `PendingAction`; execution happens through `/api/chat/confirm` with the user's explicit choice.
- **No arbitrary code execution** — no `eval`/`exec`, no shell/subprocess, no model-generated code. A test parses every backend module to enforce this.
- **Secrets server-side only** — the API key lives in `.env`, is read only by the backend and is never sent to the browser (the UI only learns whether a key is present).
- **Safe output rendering** — all user/DB/model text is HTML-escaped before insertion; markdown rendering is a small escaped formatter (`renderLite`).
- **Uploads** — extension allowlist (pdf/txt/md), 10 MB cap, generated storage filenames (original name kept only as metadata), extraction errors reported clearly.
- **Errors are never swallowed** — failures return structured JSON errors and are logged with tracebacks; the UI shows banners/toasts and lets you retry.

---

## Deliberately out of scope (MVP limits)

- **No Gmail / inbox / sending integration.** The Email Assistant analyses text you paste and saves reply drafts that you copy into your own email client.
- **No user accounts or authentication.** It is a single-user local tool bound to `127.0.0.1` by default. Do not expose it to the public internet as-is.
- **No background workers or scheduled jobs.** Tasks are reminders you view in the app; no notifications are sent.
- **Rule-based email analysis** is deterministic keyword/heuristic logic, not an LLM judgement.
- **Document support** is text extraction from PDF/TXT/MD only (no OCR for scanned PDFs, no DOCX/XLSX).
- **Flask development server** is used for local use; deploy behind a production WSGI server (waitress/gunicorn) if you host it.
- **No streaming responses** — the assistant replies once the agent finishes its tool rounds.

---

## Manual acceptance walkthrough

1. **Lead → CRM:** CRM / Leads → New lead → fill name/email → Save. The row appears, the tab counts update, and Overview's “Total leads” increases.
2. **Task → visible:** Tasks → New task → pick “Tomorrow” → Save. The task appears with its due date; Complete/Reopen and filters work.
3. **Email draft:** Email Assistant → paste an email → Analyze (works without a key) → New draft → write → Save. Copy reply copies the text. With a key: Generate AI reply saves a draft marked AI.
4. **Document:** Documents → upload a `.txt`/`.pdf` → text, key dates and key amounts appear. With a key: Summarize with AI stores a summary.
5. **Persistence:** stop the server, run `python run.py` again — every record is still there.
6. **Dashboard == DB:** Overview counts match the rows in CRM, Tasks, drafts, documents and Activity History (also verified by tests that compare `/api/dashboard` with direct SQL counts).
7. **Invalid input:** submit an empty lead name → inline “name is required.”; API returns 400 `validation_error` with `field`.
8. **Missing key:** Assistant → send any message → clear “AI provider not configured” banner with a Settings link; no fake reply is created.
9. **Agent actions (with key):** ask “Add a lead named Priya Nair from Nair Interiors who needs a website redesign” → the reply shows a tool chip and the lead appears in CRM. Ask it to delete that lead → a confirmation card appears; confirm → deleted.
10. **Secrets:** run `git ls-files` — `.env`, `*.db` and `uploads/*` (except `.gitkeep`) are absent.

---

## Pushing to GitHub

The repository is already initialised with an initial commit. To publish it:

```powershell
# 1. create an empty repository on GitHub (no README/licence), then:
git remote add origin https://github.com/<your-username>/gt-automate-ai.git
git branch -M main
git push -u origin main
```

`.env` is git-ignored, so your API key is **not** pushed. On another machine, clone the repo, copy `.env.example` to `.env` and add your own key.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| 503 `ai_not_configured` (sidebar says “AI key not configured”) | Add `AI_API_KEY` to `.env` and restart `run.py`. Check **Settings** for the exact missing field. |
| `POST /api/ai/test` fails with provider error | Verify the key, `AI_PROVIDER` spelling, model name and internet access. Provider messages (e.g. invalid key, rate limit) are shown in Settings. |
| `custom` provider shows missing fields | Set both `AI_BASE_URL` and `AI_MODEL` in `.env`. |
| Upload rejected | Only `.pdf`, `.txt`, `.md`, non-empty, ≤ 10 MB. Scanned image-only PDFs have no extractable text. |
| Port 5000 in use | Set `PORT=5001` in `.env` and restart. |
| Start fresh | Stop the server, delete `backend/data/gt_automate.db` and files in `uploads/` (keep `.gitkeep`), restart. |

    ** Public URL - https://ba-automateai.onrender.com**
    
