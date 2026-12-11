# AGENTS.md — repository guide

This repository builds an autonomous **freelance agent** whose first job role is
**social media manager**. It is built on the OpenHands Software Agent SDK.

## Architecture (three layers)

1. **Deterministic toolkit** (`freelancer/`) — the agent's "hands". Pure Python,
   unit-tested, no LLM required for most of it. Exposed as a CLI:
   `python -m freelancer ...`.
2. **Control room** (`freelancer/dashboard.py` + `freelancer/ui/`) — a FastAPI
   app with Basic auth, JSON APIs, a single-page UI, a live-login browser
   (Playwright + Xvfb + x11vnc + noVNC) and a VNC WebSocket proxy.
3. **Agent layer** (`freelancer/agent.py`, `skills/`) — the agent's "brain". An
   OpenHands SDK `Agent` with a persona, playbooks and tools (terminal, file
   editor, task tracker, browser). It drives the toolkit.

The LLM is accessed two ways, both from the same config:
- Toolkit LLM calls use `freelancer/llm.py` (`OpenAICompatibleClient`).
- The autonomous loop uses the SDK `Agent`/`Conversation`.

## Key files

- `freelancer/config.py` — env/config loading, derived paths, guardrails.
- `freelancer/models.py` — pydantic domain models (Job, Application, HumanTask,
  Engagement, ContentPlan, EmailMessage, PostLog).
- `freelancer/storage.py` — SQLite repository (JSON blob + indexed columns).
- `freelancer/persona.py`, `freelancer/cv.py` — persona, CV tailoring, PDF/HTML.
- `freelancer/search.py` — keyless job providers (LinkedIn guest, RemoteOK,
  Arbeitnow, Jobicy) + Tavily/file/demo + scoring and dedupe.
- `freelancer/websearch.py` — Tavily + keyless Google News RSS.
- `freelancer/apply.py` — application package + approval/escalation.
- `freelancer/email_client.py`, `freelancer/email_triage.py` — email + triage.
- `freelancer/social.py`, `freelancer/trends.py` — content planning, publishing,
  trend research, login handoff.
- `freelancer/browser.py` — Playwright persistent sessions, live login capture,
  session test, composer screenshots.
- `freelancer/publishers.py` — real per-platform publishing from a saved session.
- `freelancer/design.py` — Pillow design engine (1080 px templates).
- `freelancer/ads.py` — ad briefs, deep links, `ads_setup` human tasks.
- `freelancer/human.py` — human-in-the-loop task queue + alerts.
- `freelancer/agent.py` — SDK agent builder + workflow prompts.
- `freelancer/daemon.py`, `freelancer/dashboard.py` — scheduler + control room.
- `freelancer/ui/` — `index.html`, `styles.css`, `app.js` (single-page UI).
- `freelancer/cli.py` — the CLI (`freelancer` / `python -m freelancer`).
- `persona/`, `skills/` — editable identity, CV, voice and playbooks.
- `Dockerfile`, `entrypoint.sh`, `render.yaml` — deployment.

## Commands

```bash
# install
pip install -r requirements.txt      # or: pip install -e ".[dev]"
pip install -e .                     # provides the `freelancer` console script
python -m playwright install --with-deps chromium   # for live login

# test (no network / no live LLM; deterministic fake LLM)
python -m pytest -q

# run the control room
python -m freelancer dashboard --host 0.0.0.0 --port 8000

# toolkit
python -m freelancer init
python -m freelancer jobs search --provider remote
python -m freelancer jobs shortlist <job_id>
python -m freelancer apply <job_id>
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com
python -m freelancer engagements accept <job_id>
python -m freelancer trends <engagement_id>
python -m freelancer social plan <engagement_id> --days 7
python -m freelancer social publish <plan_id> --dry-run
python -m freelancer agent run --workflow daily
python -m freelancer daemon --once

# docker / deploy
docker build -t freelance-agent .
docker run --rm -p 8000:8000 -v "$PWD/data:/data" -e LLM_API_KEY=... freelance-agent
```

## Conventions & gotchas

- Runtime state lives in `data/` (gitignored): SQLite DB, generated CVs,
  designs, outbox/inbox `.eml`, browser sessions, logs. On Render the disk is
  mounted at `/data` (`DATA_DIR=/data`).
- The **live profile** is `data/profile.yaml` (gitignored); `persona/profile.yaml`
  is only the sample fallback. Never commit a user's real profile, email or
  phone. `Settings.profile_path` resolves the live file; all persona loads use it.
- **Safety default**: `AUTO_SUBMIT_APPLICATIONS`, `AUTO_POST`,
  `AUTO_REPLY_EMAILS` all default **false**. The agent prepares work and files a
  `HumanTask`; a human approves via `tasks resolve` or the Tasks page. Never
  create accounts, enter passwords, or bypass logins.
- Publishing uses a Playwright `storage_state` the human captured after logging
  in themselves. Sessions are bearer tokens in `data/sessions/` with `0600`.
- **Auth middleware**: do not wrap `call_next` in the Basic-auth `try/except`.
  A broad `except` around `call_next` turns endpoint errors into 401s. Compute
  `ok` inside the try, call `call_next` after it.
- **noVNC path**: the iframe must use
  `path=..%2Fvnc%2Fws%3Ftoken%3D<token>` so the viewer connects to `/vnc/ws`.
  `websockify` listens on `ws://127.0.0.1:6080/websockify`; the app proxies
  `/vnc/ws` and validates the short-lived token. Do not expose 5900/6080.
- **LinkedIn guest search** rate-limits (429). Make one request per search and
  cache for 10 minutes; RemoteOK, Arbeitnow and Jobicy fill the rest. Filter
  jobs by **title**, not description. `TITLE_KEYWORDS` holds only titles this
  role does (social, content, community, creator, influencer, copywriting);
  broad terms like "marketing"/"growth" flooded the queue with demand-gen roles.
- **Job identity** is `content_hash(company, title, canonical_url(url))`.
  `canonical_url()` strips query/fragment because LinkedIn URLs carry
  `refId`/`trackingId` that change on every search — hashing the raw URL
  re-inserted the same posting each run.
- **LinkedIn descriptions**: guest job pages sometimes expose
  `show-more-less-html__markup`, but only for a few requests before 429. Enrich
  a handful with delays; do not bulk-fetch inside the search loop.
- **Design CTA**: `_layout_block` + `_cta_box` reserve the pill's space; a long
  headline used to run underneath the CTA in `carousel`/`announcement`/`story`.
- **Shell lacks `SESSION_API_KEY`** even though the agent-server has it. When
  the toolkit reports "No LLM credentials configured", read it from the
  server process env: `export SESSION_API_KEY="$(tr '\0' '\n' < /proc/1/environ | sed -n 's/^SESSION_API_KEY=//p')"`
  and `OH_INTERNAL_SERVER_URL=http://127.0.0.1:60000`. Never print the value.
- **LinkedIn detail pages 429 immediately** after a guest search, so stored
  LinkedIn jobs carry title/company/location only. Do not write a tailored
  application from a title alone — ask the human for the ad text or to apply.
- **Parallel sessions share `data/`.** Two conversations running the same daily
  routine produce duplicate content plans, applications and approval tasks. Before
  reporting, mark duplicate plans `superseded`, resolve the duplicate approval
  tasks with a note, and keep one canonical plan (preferably the one with designs).
- **Cover letters**: the model appends its own commentary after a `---` rule or as a
  trailing `*(150 words, three paragraphs...)*` note. `persona._strip_cover_notes`
  removes it at generation time and `apply._cover_paragraphs` strips greeting,
  sign-off and the name line again for the email body (the body adds its own).
  Keep paragraph breaks when rewriting that helper - joining lines flattens the
  body into one block.
- **Design templates**: `render_design` takes `eyebrow`/`cta` for every template;
  the `carousel` branch draws them now, with the slide progress bar above the
  handle/dot footer row so nothing overlaps.
- **Toolkit LLM**: `llm-proxy.app.all-hands.dev` returns 401 here. The working
  endpoint is the local agent-server (`OH_INTERNAL_SERVER_URL`, usually
  `http://127.0.0.1:60000/v1`) with `SESSION_API_KEY` sent as `x-session-api-key`;
  the key can be read from `/proc/<agent-server pid>/environ`.
- **`Settings` has no `location`** field. Use the persona profile's `location`
  (`_profile_dict(settings).get("location")`) for job search.
- **UI jobs order**: the backend returns `found_at DESC`; `renderJobs()` re-sorts
  social/LinkedIn roles first and shows a source chip. Keep that behavior.
- **Emoji fonts**: the Docker image installs `fonts-noto-color-emoji`; without
  it emoji render as boxes in screenshots.
- **Live login**: `BROWSER_HEADLESS=false` + `DISPLAY=:99` so Chromium renders
  to Xvfb. `entrypoint.sh` starts Xvfb, x11vnc, websockify and the app on
  `$PORT` (default 8000).
- **Render**: persistent disks require Starter or above; free plan is ephemeral.
  `APP_PASSWORD` is generated by `render.yaml`; health check is `/healthz`.
- `build_llm` prefixes `openai/` for litellm when a custom `LLM_BASE_URL` is set
  (litellm needs a provider prefix). The toolkit client does **not** use
  litellm, so it sends the raw model name.
- `run_agent` sets `PYTHONPATH`/`FREELANCER_ROOT`/`FREELANCER_DATA_DIR` so the
  agent's terminal tool can run `python -m freelancer` regardless of cwd.
- In this environment a live model is reachable via the local agent-server:
  `SESSION_API_KEY` + `OH_INTERNAL_SERVER_URL` (model `openhands_Default`).
- Tests use `tests/conftest.py::route_llm` (a fake LLM router) — do not call a
  real model in tests.
- The shipped persona is an example (Maya). The Home page shows an onboarding
  banner until the user replaces it.

## Testing

- `python -m pytest -q` — 44 tests, no network.
- Live UI was exercised with Playwright: page routing, design generation, a real
  LinkedIn login session, noVNC handshake, auth. Re-run manually after UI
  changes.

## Style

- Minimal, focused changes; keep modules small and typed.
- No secrets in code or logs; secrets only via env.
- Add tests for behavior in the toolkit; the agent layer is declarative.
