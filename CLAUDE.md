# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

**Full stack (Docker):**
```bash
docker-compose up --build          # frontend :80, backend :8000
```

**Frontend only (from `frontend/`):**
```bash
npm install && npm run dev         # Vite dev server at :5173
npm run lint                       # ESLint
npm run build                      # production build → dist/
```

**Backend only (from `backend/api/`):**
```bash
pip install -r requirements.txt
ENVIRONMENT=development uvicorn main:app --reload --port 8000
```

**Lambda package:**
```bash
python build_lambda.py             # → terraform/api_deployment.zip
```

**Terraform deploy (from `terraform/`):**
```bash
terraform apply
# api_deployment.zip must already exist in terraform/ before plan/apply
# IAM roles (iam.tf) are created by Terraform
```

**Deploying into a new AWS account** (any account ID not in the current state):
```bash
# 1. Configure credentials (aws configure / SSO), then confirm the account.
#    The identity needs rights to create IAM roles.
aws sts get-caller-identity

# 2. reserved_concurrent_executions = 8 in lambda.tf needs an account
#    concurrency quota of >= 18 (AWS keeps 10 unreserved). New accounts often
#    have 10 — check, and drop that line if ConcurrentExecutions < 18:
aws lambda get-account-settings --query AccountLimit.ConcurrentExecutions

# 3. Archive the old state — it references the old account and cannot be reused:
mv terraform/terraform.tfstate{,.backup} <somewhere outside terraform/>

# 4. python build_lambda.py && cd terraform && terraform init && terraform apply
# 5. Copy the new cognito_user_pool_id / cognito_client_id into
#    frontend/src/aws-exports.js, and api_endpoint_url into frontend/.env.local
#    + root .env AWS_ACCOUNT_ID.
# 6. Create the Amplify app, deploy the frontend, then set frontend_url in
#    terraform.tfvars to the new main.<appId>.amplifyapp.com URL and re-apply
#    so API Gateway CORS and the Lambda FRONTEND_URL match.
# 7. Add the new Amplify URL + API Gateway callback to the Google OAuth client.
```

**Quick Lambda deploy (no Terraform):**
```bash
python build_lambda.py
aws lambda update-function-code --function-name smart_scheduler_api \
  --zip-file "fileb://terraform/api_deployment.zip" --region us-east-1
```

**Frontend deploy to Amplify (Git-connected — auto-builds on push):**

App `d36c9fiornokr6` is connected to `github.com/stavhecht/Smart-Scheduler`, branch
`main`, with auto-build on. Pushing to `main` deploys to
https://main.d36c9fiornokr6.amplifyapp.com — no manual zip step.

```bash
# Force a rebuild without pushing (e.g. after changing an env var):
aws amplify start-job --app-id d36c9fiornokr6 --branch-name main \
  --job-type RELEASE --region us-east-1
```

Two settings the app needs that are easy to lose when recreating it:

- **`VITE_API_URL` must be set as an Amplify env var.** The build runs in Amplify CI
  where `frontend/.env.local` does not exist (it is gitignored), and
  `apiClient.js` silently falls back to `http://localhost:8000` — the build succeeds
  and ships a frontend that cannot reach the backend.
- **A SPA rewrite rule is required.** `frontend/public/_redirects` is Netlify syntax
  and Amplify ignores it; Amplify's stock `/<*> → /index.html (404-200)` rule is also
  not enough, because S3 301-redirects `/profile` to `/profile/` before the 404 rule
  can fire. Use the regex rule instead:
  `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json)$)([^.]+$)/>`
  → `/index.html` with status `200`.

After recreating the Amplify app, the new `main.<appId>.amplifyapp.com` URL must go
into `frontend_url` (terraform.tfvars + variables.tf) and be re-applied, or API
Gateway CORS and the Lambda's `FRONTEND_URL` still point at the old, dead domain.

## Architecture

### Request Flow (Single Proxy Endpoint)

All frontend API calls go through a single endpoint — **`POST /api/proxy`**. It has **no** gateway authorizer (a gateway JWT authorizer can't validate Cognito *access* tokens): a no-auth `OPTIONS /{proxy+}` route answers the CORS pre-flight, and the backend validates the access token itself. The only other route is the Google webhook.

- `apiClient.js` sends `POST /api/proxy` with the Cognito access token in the `Authorization: Bearer <jwt>` header and a JSON body `{ action, data }`. The token stays off the URL / out of access logs; the body has no URL-length limit.
- The backend's `/api/proxy` handler in `main.py` validates the token via `cognito-idp:GetUser` (see `src/common/auth.py:validate_access_token`), then calls `src/handlers/api/dispatcher.py:dispatch`.
- Unexpected backend errors come back as HTTP 200 with `body.status === 'error'`; deliberate `HTTPException`s (400/403/404/409) keep their status code. `apiProxy` throws on both.
- On a 401 the client force-refreshes the access token and retries the request once.
- Components call `apiProxy(action, data)` directly with the action string (e.g. `apiProxy(`accept:${id}`)`); a few named helpers (`apiScoreSlot`, `apiParseMeetingNL`, demo/watch helpers) wrap common ones. The full action list is in `dispatcher.py`.

### Backend Package Structure (`backend/api/src/`)

```
src/
├── common/
│   ├── auth.py              # Token validation (validate_access_token, get_current_user_from_request)
│   ├── calendar_client.py   # Google Calendar OAuth2 + event read/write
│   ├── dynamo.py            # DynamoDB client singleton (get_db())
│   ├── openai_client.py     # Gemini client (OpenAI-compatible endpoint, stdlib urllib) — NL meeting parsing + shared _post
│   ├── mock_calendar.py     # Demo-mode personas — synthetic calendars, no network
│   └── timezone.py          # get_tz_offset_hours()
├── core/
│   ├── fairness.py          # FairnessEngine class + global `engine` singleton
│   └── ai_fairness.py       # score_meeting_with_ai() — primary AI scorer (gemini-3.5-flash-lite)
├── database/
│   ├── models.py            # Pydantic models (UserProfile, MeetingRequest, SuggestedTimeSlot, FairnessState, MeetingLogEntry)
│   └── repository.py        # UserRepository, MeetingRepository, CalendarRepository, AIFairnessRepository
└── handlers/
    ├── api/
    │   ├── dispatcher.py    # Routes action strings → handler functions
    │   ├── meetings.py      # handle_create_meeting, handle_book, handle_accept, etc.
    │   ├── profile.py       # handle_profile, handle_update_profile, handle_list_users, etc.
    │   ├── calendar.py      # handle_calendar_status, handle_oauth_url, handle_oauth_callback, etc.
    │   ├── demo.py          # Demo mode: provisions two mock colleagues on toggle
    │   └── _scheduling.py   # Runs the slot pipeline + dispatches AI scoring
    ├── lambda_entry.py      # sfn_router() — routes the async AI-scoring self-invoke
    └── workflow/            # Slot pipeline steps, run in-process by run_local_steps
        ├── fetch_participants.py
        ├── generate_slots.py
        ├── calculate_fairness.py
        └── store_results.py
```

### Lambda Dual-Dispatch (`main.py:handler`)

1. **Async AI-scoring self-invoke** — detected by `sfn_action` key (name is historical) → `sfn_router()` in `lambda_entry.py` → `run_ai_scoring_job`.
2. **API Gateway invocations** — everything else → Mangum → FastAPI → `/api/proxy` → `dispatcher.dispatch()`.

**Local development:** when `AWS_ACCOUNT_ID` is not set (local uvicorn) or `ENVIRONMENT=development`, AI scoring runs inline instead of via the async self-invoke.

### Action Dispatch (`dispatcher.py`)

Two lookup tables: `EXACT` (exact match) and `PREFIX` (prefix match). Adding a new action means adding an entry to one of these tables and implementing the handler in `meetings.py`, `profile.py`, or `calendar.py`.

Key actions:

| Action | Handler |
|---|---|
| `profile`, `update_profile`, `profile_stats`, `list_users` | `profile.py` |
| `meetings`, `create_meeting`, `score_slot`, `parse_meeting_nl` | `meetings.py` |
| `book:<id>:<slot>`, `accept:<id>`, `decline:<id>`, `cancel:<id>`, `edit:<id>`, `reschedule:<id>`, `book_custom:<id>`, `meeting_log:<id>` | `meetings.py` |
| `calendar_status`, `calendar_events`, `oauth_url:<p>`, `oauth_callback:<p>`, `calendar_disconnect:<p>`, `register_calendar_watch`, `stop_calendar_watch`, `check_calendar_sync` | `calendar.py` |
| `reset_fairness`, `get_public_profile:<id>`, `shared_meetings:<id>` | `profile.py` |
| `demo_status`, `demo_enable`, `demo_disable` | `demo.py` |

### Demo Mode (`src/handlers/api/demo.py` + `src/common/mock_calendar.py`)

A per-user toggle (Settings → Calendars) that provisions two mock colleagues —
`demo-jensen` and `demo-mark` — as real users with synthetic calendars, so meeting
creation can be demoed without anyone connecting Google.

- `mock_calendar.PERSONAS` holds each persona's weekly busy pattern in local time.
  It is expanded relative to the requested window at read time, so the calendars
  are never stale. Jensen's mornings and Mark's afternoons are blocked, they share
  a Tuesday all-hands (the one majority conflict), and Mark has an all-day Friday.
- `calendar_client.get_user_busy_slots` falls back to `mock_calendar.get_mock_events`
  after Google, so mock busy blocks flow into `generate_slots`, the fairness
  engine and the AI scorer unchanged. It returns `[]` for users without a MOCKCAL record.
- `list_users` hides the demo users from accounts with demo mode off; disabling demo
  mode leaves their records in place because past meetings may reference them.
- Demo colleagues auto-accept (`_demo_auto_accepts` / `_log_demo_accepts` in
  `meetings.py`) the moment a time is booked — nobody can sign in as them — so a
  booking with only demo invitees goes straight to `confirmed`. Their fairness is
  pinned at 50 (`_fairness_is_pinned`).
- `write_meeting_to_calendars` filters out mock users. It creates **one** event in
  the organizer's Google Calendar with the other connected users as attendees (Google
  adds it to their calendars); only if the organizer isn't connected does each
  connected participant get a private copy.
- `calendar_status` gains `demo: {enabled, users}` and `mock: {connected, persona}`.
  The frontend treats demo mode as a connected calendar so creation is not gated.

### Slot Pipeline (`_scheduling.run_local_steps`)

Runs in-process on create, edit (pending), reschedule and the all-declined reshuffle:
`fetch_participants → generate_slots → calculate_fairness → store_results` (`workflow/`).
Step Functions was removed: it ran the same four steps as extra Lambda invocations
while the API Lambda waited, so it only added cost and latency.

### Meeting writes and the fairness ledger (`meetings.py`)

- `MeetingRepository.update_meta` is a **versioned** full write (`version` attribute):
  it raises 409 if the meeting changed since it was read. Re-reading and retrying is
  the client's job. `set_fields` updates only given fields (AI verdict, calendar event
  ids) and bumps `version`, so a stale full write can't erase them.
- Fairness is charged **once per user per booking** by `_save_and_charge`, which
  records each charge on the meeting as `fairnessDeltas: {userId: delta}` in the same
  versioned write (charges are refunded if that write loses a race). Reschedule,
  the all-declined reshuffle and cancel refund exactly those deltas
  (`reverse_fairness_delta`) and clear the map. Meetings booked before this change
  have no `fairnessDeltas`, so they refund nothing.
- Book / book_custom require the caller to be the organizer and the meeting to be
  `pending`; `book` also requires a stored candidate slot (`SLOT#<isoformat()>`).

### AI Fairness Scoring (inline — `_scheduling._run_ai_inline`)

In Lambda, AI scoring runs **off the critical path**: `dispatch_or_run_ai` async-invokes the same Lambda (`sfn_action: run_ai_scoring`), and the frontend polls `meetings` until the `ai*` fields appear. Locally it runs inline and the result is in the create response.

- **Trigger**: `_scheduling.run_or_schedule` / `handle_reschedule` call `dispatch_or_run_ai()` after the slot pipeline stores slots. The job writes only its `ai*` fields to META (`set_fields`). Failures are caught and logged; the meeting flow continues with heuristic scores already in DynamoDB.
- **AI is primary**: `src/core/ai_fairness.py` calls **gemini-3.5-flash-lite** and the AI score **replaces** the heuristic score as the primary `score` field on each slot. The heuristic score is preserved in the `explanation` text as a fallback reference.
- **Storage**:
  - Each slot's `score` and `aiScore` fields are updated in DynamoDB with the AI value
  - `MEET#<id> / META` — `aiAnalysis` dict added (bestSlot, bestSlotReason, summary, calendarSuggestions, meetingFairnessScore)
  - `MEET#<id> / AIHIST#<ts>` — audit trail (TTL 90 days) via `AIFairnessRepository`
  - `USER#<id> / AIFAIRHIST#<ts>` — per-user fairness trajectory (TTL 365 days), feeds back into the next AI call as historical context
- **Privacy**: calendar event titles/locations/attendee emails are stripped before sending to Gemini; only start/end/duration/attendee-count is sent.
- **Cost guard**: participants capped at 25, events per participant capped at 40, history entries capped at 20 — bounded context window per call.
- **Failure mode**: if `GEMINI_API_KEY` is unset or the API errors, `_run_ai_inline` returns `None` and the meeting is returned with heuristic-only scores. Handler logs use the `[ai_inline]` prefix.
### AI Scoring (`src/common/openai_client.py`)

Talks to Gemini through its OpenAI-compatible endpoint
(`generativelanguage.googleapis.com/v1beta/openai/chat/completions`) with stdlib `urllib` —
no SDK is bundled. The module name and `OpenAIScoreError` are historical. `ai_fairness.py`
reuses its `_post`. Hard-fails with `OpenAIScoreError` on any error — the deterministic
fairness engine always runs first and AI scoring is additive. Requires `GEMINI_API_KEY`.
Model `gemini-3.5-flash-lite` (override with `AI_PARSER_MODEL`); `gemini-2.5-*` is closed to
new keys, and `gemini-3.5-flash` takes 12s+ even at minimal reasoning, too slow for the 30s Lambda.

Public entry point:
- `parse_meeting_intent(text, today_iso, known_users)` — called by `handle_parse_meeting_nl` in `meetings.py` to extract structured fields from a natural-language meeting request (`apiParseMeetingNL` in the frontend)

### Fairness Engine (`src/core/fairness.py`)

Single `FairnessEngine` class, global `engine` singleton. Key concepts:
- **User score** (0–100): credit/debt balance model. `score = 50 + balance` (clamped 0–100). 50 = neutral. Balance shifts on each booking:
  - weekend/very-off-hours slot → +15 (sacrifice rewarded)
  - off-peak slot → +8
  - standard working-hours slot → −4
  - prime-time slot → −10 (great deal costs you)
  - cancellation → −5 (penalty for breaking others' plans)
  - Balance drifts toward 0 at 2%/day (max 30%) so old history fades. `decayed_balance` applies it, and every write stores the decayed balance with a fresh `lastUpdatedAt` — otherwise the next booking would undo the fade.
- **Slot score** (0–100): `time_score − load_penalty + equity_bonus − conflict_penalty`
  - `time_score` = avg of `HOUR_WEIGHTS × day_weight × 100` across all participant local times
  - `load_penalty` = up to −30 based on participants' meetings this week
  - `equity_bonus` = ±15 (rewards slots where high-fairness participants get convenient time)
  - `conflict_penalty` = 12 pts per participant with a calendar conflict, capped at 36

### DynamoDB Access Pattern (`src/database/repository.py`)

Single-table design (`SmartScheduler_V1`). Three repository classes: `UserRepository`, `MeetingRepository`, `CalendarRepository`. Key schema:
- `PK=USER#<id>`, `SK=PROFILE` — user profile
- `PK=USER#<id>`, `SK=FAIRNESS` — fairness scores / load metrics
- `PK=USER#<id>`, `SK=PART#<requestId>` — participation index (used to look up a user's meetings)
- `PK=USER#<id>`, `SK=OAUTH#<provider>` — OAuth tokens (Google/Microsoft)
- `PK=USER#<id>`, `SK=GCAL_WATCH` — active Google Calendar push-notification channel
- `PK=MEET#<requestId>`, `SK=META` — meeting metadata (`MeetingRequest`) + `version` (optimistic lock) + `fairnessDeltas` (per-booking charges)
- `PK=MEET#<requestId>`, `SK=SLOT#<startIso>` — candidate time slots (`SuggestedTimeSlot`)
- `PK=MEET#<requestId>`, `SK=LOG#<timestamp>` — audit log entries
- `PK=MEET#<requestId>`, `SK=AIHIST#<ts>` — AI scoring audit trail (TTL 90 days)
- `PK=USER#<id>`, `SK=AIFAIRHIST#<ts>` — per-user AI fairness trajectory (TTL 365 days)
- `PK=GCAL_CHANNEL#<channelId>`, `SK=LOOKUP` — reverse lookup: channelId → userId
- `PK=USER#<id>`, `SK=MOCKCAL` — demo persona assignment (synthetic calendar)
- `PK=USER#<id>`, `SK=DEMOMODE` — per-user demo-mode flag

`BaseDBModel` in `models.py` has a `model_validator` that recursively converts `Decimal` → `int`/`float` on every DynamoDB read. All writes must convert floats → `Decimal` before storing.

### Frontend State Management (`App.jsx`)

State is lifted to `AppContent` in `App.jsx`. No global store — all data flows via props. Key state:
- `profile`, `meetings`, `calendarStatus` — loaded on mount via `Promise.all`, meetings auto-polled every 60s.
- `targetProfile` — public profile modal (global, controlled from any route).
- `showGlobalCreate` / `meetingPrefill` — global create modal triggered from calendar, people view, or `⌘K` palette.
- `selectedMeeting` — drives `MeetingDetailModal`.
- OAuth callback params captured in `useState` initializer on mount (before React Router cleans the URL).

Key components in `frontend/src/components/`:
- `MeetingDashboard.jsx` — main scheduling UI (meeting list, status, actions)
- `MeetingDetailModal.jsx` — detail/action modal for a single meeting
- `CreateMeetingModal.jsx` — meeting creation flow with slot selection
- `CalendarView.jsx` — calendar display
- `PeopleView.jsx` — user directory / people search
- `ProfileView.jsx` — current user profile & fairness metrics
- `PublicProfile.jsx` — public-facing profile view
- `CommandPalette.jsx` — `⌘K` global command palette

`frontend/src/context/ToastContext.jsx` provides a global toast notification context.

### Calendar Integration (`src/common/calendar_client.py`)

Supports Google Calendar (OAuth2). A failed token refresh deletes the stored tokens only on `invalid_grant`; transient errors keep them. Google push notifications land at `POST /webhook/google-calendar` (public, no JWT) and bump a `changeToken` in DynamoDB, which the frontend polls to detect changes.

## Key Env Vars

| Variable | Where set | Purpose |
|---|---|---|
| `TABLE_NAME` | Lambda / `.env` | DynamoDB table name |
| `AWS_ACCOUNT_ID` | Lambda | **Absent locally** → AI scoring runs inline instead of async |
| `FRONTEND_URL` | Lambda | CORS allow-origin |
| `GEMINI_API_KEY` | Lambda / `.env` | Gemini for inline AI scoring + NL meeting parsing; absent → heuristic-only fallback. Terraform var `gemini_api_key` |
| `AI_FAIRNESS_MODEL` | Lambda | Defaults to `gemini-3.5-flash-lite`; override to pin a different model |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Lambda | Google Calendar OAuth |
| `ENVIRONMENT` | local only | Set to `development` for local uvicorn + `.env` loading |
| `VITE_API_URL` | frontend `.env.local` | Backend URL for the Vite dev server (default: `http://localhost:8000`) |

### Local `.env` file

When `ENVIRONMENT=development`, `main.py` auto-loads `Smart-Scheduler/.env` (three directories above `backend/api/main.py`). Minimum required keys for local development:

```
TABLE_NAME=SmartScheduler_V1
AWS_DEFAULT_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_SESSION_TOKEN=...   # only if using temporary credentials (SSO / assumed role)
```

To point the Vite dev server at a local backend, create `frontend/.env.local`:
```
VITE_API_URL=http://localhost:8000
```

## Tests

Backend: `backend/api/tests/` (pytest, no AWS calls — the DB is stubbed). From `backend/api/`:
```bash
python -m pytest tests     # needs fastapi, pydantic, boto3, pytest installed
```
Covers the fairness engine (UTC conversion, deltas, fade) and the per-booking fairness ledger. `build_lambda.py` excludes `tests/` from the zip. No frontend tests.

## Terraform Notes

- `terraform.tfvars` exists but is gitignored (it holds the Gemini key and Google client secret). Defaults in `variables.tf` cover a fresh clone.
- `iam.tf` creates the Lambda role (DynamoDB, self-invoke). ARNs are built from names + `data.aws_caller_identity`, so the config follows whichever account the credentials belong to. A missing self-invoke grant fails silently (AI falls back to inline).
- `prevent_destroy` on the Cognito user pool: any plan that would replace it hard-errors. In a new account start from empty state rather than trying to destroy.
- `lifecycle { ignore_changes = [target] }` on API Gateway (import drift).
- `lifecycle { ignore_changes = [explicit_auth_flows] }` on Cognito client.
- `api_deployment.zip` must exist in `terraform/` before `terraform plan/apply` — run `python build_lambda.py` first.
- `frontend/src/aws-exports.js` is **not** managed by Terraform — update it manually after any Cognito pool/client recreation.
