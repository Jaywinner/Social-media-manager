# Freelance Agent — an autonomous social media manager

An autonomous **freelancer** built on the [OpenHands Software Agent SDK](https://docs.openhands.dev/sdk).
Its first role is **social media manager**, but the design is role-agnostic.

It has a persona, a CV, an inbox, a job pipeline, a design studio, and a real
browser it can use — with your permission — to operate your social accounts. It
finds relevant roles, tailors its CV to each one, applies, triages email, and
once it wins a job it does the work: trend research, content calendars, branded
graphics, publishing, and ad planning. Anything that needs a human becomes a
task it files and waits on.

![The control room](docs/control-room.png)

## What it does

- **Finds real jobs, with no API keys.** LinkedIn's public guest search,
  RemoteOK, Arbeitnow and Jobicy are queried, filtered to social/content/
  marketing roles, deduplicated and scored against the persona.
- **Tailors the CV and cover letter** truthfully for each role, renders PDF +
  HTML, and either sends the application or files an approval task.
- **Runs the inbox.** Classifies replies (interview, offer, rejection, client
  request), drafts responses, updates application statuses.
- **Turns a win into a client engagement** with its own brand kit, audience,
  tone and social accounts.
- **Does the social media work.** Live trend briefs (Google News RSS, or Tavily
  if you add a key), weekly content plans with ready-to-post captions, and a
  Pillow design studio that produces real 1080 px graphics.
- **Logs into real accounts the safe way.** You sign in yourself in a live
  Chromium window; the agent captures the session and operates from it. No
  passwords, no API keys, 2FA and CAPTCHAs stay with you.
- **Publishes with approval.** Dry-run by default; real posting only when a
  session is connected and you approve.
- **Plans ads.** Ad briefs, budgets, audiences, deep links into Meta Ads
  Manager, and a human task when a new ad account is needed.
- **Keeps a human in the loop.** A task queue for approvals, logins, missing
  details and CAPTCHAs, with console / webhook / email alerts.

## The control room

The dashboard is a single-page "control room" served by FastAPI:

| Page | What it does |
|---|---|
| **Home** | Today's state, what needs you, connected channels, recent posts |
| **Accounts** | Connect real social accounts with a Login button and a live browser |
| **Studio** | Generate branded designs, plan a content week, preview and publish |
| **Jobs** | Search live roles, shortlist, tailor CV and apply |
| **Inbox** | Triage messages and approve replies |
| **Clients** | Engagements, brand briefs, trends, ad plans |
| **Tasks** | Approve, reject or connect; the agent waits for you |
| **Profile** | The human the agent represents (name, skills, links, rates) |
| **Settings** | Model, search, email and guardrails (secrets stay server-side) |

## Connect real accounts — no API keys

This is the core of the social-media workflow.

1. Open **Accounts → Connect account** and pick a platform.
2. Click **Start live login**. A real Chromium window opens on the server.
3. Sign in **yourself** in that window — password, 2FA, CAPTCHA, passkeys, all
   yours. The agent never sees the credentials.
4. When the login page is gone, the session is captured automatically. You can
   also press **I'm logged in**.
5. The account shows **session saved**. The agent reuses the session to publish,
   check insights, or open the composer.

![Live login](docs/live-login.png)

How it works under the hood:

- Playwright launches a persistent Chromium under `Xvfb`.
- `x11vnc` + `noVNC` stream that browser into the dashboard, proxied through the
  same web port (no extra ports to open on Render).
- The session is saved as a Playwright `storage_state` JSON in
  `data/sessions/` with `0600` permissions.
- `AUTO_POST=false` by default. Publishing is always an approval away.

For **Meta Business Suite / ads**, connect the `meta_business` account the same
way. If a new ad account is required, the agent files an `ads_setup` task with
the correct deep link so you can create it; it then operates it from your
session.

Treat a saved session like a password: anyone with the file can act as you on
that platform. Keep the dashboard behind `APP_PASSWORD`, and disconnect accounts
you no longer use.

## Job discovery without API keys

`SEARCH_PROVIDER=remote` (the default) uses:

- **LinkedIn public guest search** — the most relevant social-media roles. It
  rate-limits, so the agent makes one request per search and caches for 10
  minutes.
- **RemoteOK**, **Arbeitnow** and **Jobicy** — broader marketing/content roles.
- Results are filtered to titles containing social media, content, community,
  copywriting, marketing, brand, growth, communications or digital.

Optional: set `TAVILY_API_KEY` and `SEARCH_PROVIDER=tavily` for wider web search.
Trend research uses Tavily when present, otherwise **Google News RSS** — both
keyless and live.

Default queries live in `freelancer/config.py` (`job_search_queries`) and can be
overridden with `JOB_SEARCH_QUERIES="query one|query two"`.

## Human-in-the-loop

The agent never fakes autonomy on things only a human can do. It files a
`HumanTask` (`approval`, `login_handoff`, `captcha`, `account_creation`,
`manual_apply`, `ads_setup`, `review`, …) and alerts you. Resolve it in the
**Tasks** page or the CLI:

```bash
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com
```

Irreversible actions are approval-gated by default:

| Guardrail | Default | Meaning |
|---|---|---|
| `AUTO_SUBMIT_APPLICATIONS` | `false` | Prepare, then ask before sending |
| `AUTO_REPLY_EMAILS` | `false` | Draft, then ask before sending |
| `AUTO_POST` | `false` | Dry-run, then ask before publishing |
| `REQUIRE_HUMAN_LOGIN` | `true` | Never enter credentials or bypass logins |

## Quickstart (local)

```bash
git clone https://github.com/Jaywinner/Social-media-manager
cd Social-media-manager

python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install --with-deps chromium

cp .env.example .env          # set LLM_API_KEY (and optional TAVILY_API_KEY)
export $(grep -v '^#' .env | xargs)

python -m freelancer dashboard --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>. On first run:

1. **Profile** — put in your real details (the shipped profile is an example).
2. **Settings** — add your model key if it is not already in the environment.
3. **Accounts** — connect your first channel with the live login.
4. **Jobs** — run a search; shortlist and apply.
5. **Studio** — generate a design and plan a week.

The login browser needs a display. On Linux, the Docker entrypoint starts
`Xvfb`, `x11vnc` and `websockify` for you. If you run the app directly on a
headless Linux box, start them yourself:

```bash
Xvfb :99 -screen 0 1440x900x24 -nolisten tcp &
x11vnc -display :99 -rfbport 5900 -nopw -forever -shared -bg
websockify 6080 127.0.0.1:5900 &
export DISPLAY=:99
```

On macOS/Windows, the login browser opens on your desktop instead; you can still
sign in and press **I'm logged in** in the dashboard.

### Docker (recommended for the live login)

```bash
docker build -t freelance-agent .
docker run --rm -p 8000:8000 \
  -v "$PWD/data:/data" \
  -e LLM_API_KEY=sk-... \
  -e APP_USERNAME=admin \
  -e APP_PASSWORD='choose-a-strong-one' \
  freelance-agent
```

The image installs Chromium, Xvfb, x11vnc, noVNC and websockify. The
`entrypoint.sh` starts the display stack and the app on `$PORT` (default 8000).

## Deploy to Render

The repo ships a [`render.yaml`](render.yaml) Blueprint and a
[`Dockerfile`](Dockerfile).

1. Push the repo to GitHub.
2. In Render: **New → Blueprint**, select the repo, and apply.
3. Render builds the Docker image (Chromium + Xvfb + noVNC) and creates:
   - a web service with health check `/healthz`
   - a persistent disk mounted at `/data` (5 GB)
   - a generated `APP_PASSWORD` (view it in the service's Environment tab)
4. Set the secret `LLM_API_KEY` (required for the agent, CV tailoring and content
   plans). `TAVILY_API_KEY` is optional.
5. Open the service URL. Basic auth: username `admin`, password from step 3.

Notes:

- **Persistent disk requires a paid instance type** (Starter or above). On the
  free plan, `/data` is ephemeral: the database, sessions and designs reset on
  redeploy.
- Chromium + Xvfb are memory-hungry. If the service restarts under load, move to
  a larger instance.
- noVNC is proxied through the same HTTPS port (`/novnc` + `/vnc/ws`), so you do
  **not** need to expose 5900 or 6080.
- Render terminates TLS, so the dashboard and the live login are served over
  HTTPS.
- The first build is slow because it downloads Chromium and its system
  dependencies. Later builds are cached.
- Set `BROWSER_HEADLESS=false` (already in `render.yaml`) so the login browser
  renders to the virtual display. `DISPLAY=:99` is set by the image.

## Configuration

All settings are environment variables (see `.env.example`) or an optional
`config.yaml`. Secrets are read from the environment; a runtime
`data/settings.json` (written by the Settings page) is supported for convenience
and stored with `0600` permissions. Environment variables win.

| Variable | Purpose | Default |
|---|---|---|
| `LLM_MODEL` / `LLM_API_KEY` / `LLM_BASE_URL` | Any OpenAI-compatible model | `gpt-4o-mini` |
| `SEARCH_PROVIDER` | `remote` (keyless), `tavily`, `demo`, `file` | `remote` |
| `TAVILY_API_KEY` | Optional wider search + trends | — |
| `JOB_SEARCH_QUERIES` | Pipe-separated queries | built-in |
| `EMAIL_DELIVERY` | `file` (no creds) or `smtp` | `smtp` |
| `SMTP_*` / `IMAP_*` | Real email send/read | — |
| `APP_USERNAME` / `APP_PASSWORD` | Dashboard Basic auth | `admin` / off |
| `FREELANCER_DATA_DIR` or `DATA_DIR` | Runtime state | `./data` |
| `BROWSER_HEADLESS` | Headless Chromium (no live view) | `false` |
| `BROWSER_EXECUTABLE` | Use a system Chromium | bundled |
| `LOGIN_TIMEOUT_SECONDS` | How long a login session stays open | `300` |
| `NOVNC_PATH` / `VNC_WS_URL` | noVNC assets + websockify | `/usr/share/novnc`, `ws://127.0.0.1:6080/websockify` |
| `AUTO_SUBMIT_APPLICATIONS` | Send applications without approval | `false` |
| `AUTO_POST` | Publish without approval | `false` |
| `AUTO_REPLY_EMAILS` | Send safe replies without approval | `false` |
| `REQUIRE_HUMAN_LOGIN` | Keep logins human | `true` |
| `ALERT_WEBHOOK_URL` / `ALERT_EMAIL_TO` | Human-task alerts | — |
| `MAX_AGENT_ITERATIONS` | Agent loop budget | `80` |

## CLI reference

The dashboard is the main surface, but everything is scriptable:

```bash
python -m freelancer init
python -m freelancer status
python -m freelancer persona show
python -m freelancer persona cv

python -m freelancer jobs search --provider remote
python -m freelancer jobs list
python -m freelancer jobs shortlist <job_id>
python -m freelancer apply <job_id>

python -m freelancer inbox check
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com

python -m freelancer engagements add --company Acme --platforms instagram,linkedin
python -m freelancer engagements accept <job_id>
python -m freelancer engagements login <engagement_id> --platform instagram
python -m freelancer engagements connect <engagement_id> --platform instagram --state storage_state.json

python -m freelancer trends <engagement_id>
python -m freelancer social plan <engagement_id> --days 7
python -m freelancer social publish <plan_id> --dry-run

python -m freelancer agent run --workflow daily
python -m freelancer daemon --interval 3600
python -m freelancer dashboard --host 0.0.0.0 --port 8000
```

## Design studio, content and ads

- **Designs** are generated locally with Pillow. Templates include announcement,
  quote card, stat card, story and carousel; sizes include square (1080×1080),
  portrait, story and landscape. Brand colors, handle, eyebrow, headline,
  subtext and CTA are editable. Output lands in `data/designs/` and is served at
  `/media/designs/...`.
- **Content plans** use the LLM + engagement brand brief to produce dated posts
  with platform, content type, caption, hashtags and visual brief. Publish in
  dry-run first; real publishing requires a connected session.
- **Ads** produce a campaign brief (objective, budget, duration, audience,
  angles) and a human task with a deep link to Meta Ads Manager / Business
  Suite. New ad accounts are created by you, then operated by the agent.

## Testing

```bash
python -m pytest -q
```

44 tests cover storage, CV rendering (including PDF), job de-duplication and the
keyless providers, applications, email triage, content planning/publishing, the
human-task queue, the CLI, agent construction, and the LinkedIn/RSS parsers. The
suite uses a deterministic fake LLM and does not call the network.

The live UI has been exercised with Playwright: page routing, design generation,
a real LinkedIn login session, the noVNC stream, and the auth layer.

## Security & data

- Put `APP_PASSWORD` on any public deployment. Basic auth is enforced on every
  route except `/healthz`; the VNC WebSocket uses a short-lived token.
- Saved social sessions are bearer tokens. They live in `data/sessions/` with
  `0600` permissions. Do not commit `data/`, `.env`, or `config.yaml`.
- Your profile is saved to `data/profile.yaml`, not the repo. The repo ships a
  sample profile; replace it in the UI. On Render, `data/` is the persistent
  disk, so your profile and sessions survive redeploys.
- The dashboard can act as you on connected platforms. Run it on a trusted host,
  use HTTPS (Render provides it), and disconnect accounts you no longer need.
- The agent never asks for or stores social passwords. It never creates accounts
  or solves CAPTCHAs; those are human tasks.
- The LLM key is server-side. The browser talks only to the dashboard.

## Honest limitations

- **LinkedIn guest search is rate-limited.** The agent caches for 10 minutes and
  makes one request per search; if LinkedIn returns 429, the other boards fill
  the list. Try again later for more LinkedIn roles.
- **Platform UIs and selectors change.** Real publishing can fail; the agent
  logs the failure and files a task rather than pretending it posted.
- **Automation may violate a platform's terms.** Use your own accounts, follow
  each platform's rules, and keep human approval on irreversible actions.
- **Email needs SMTP/IMAP** for real sending and reading. The default file
  delivery writes `.eml` files to `data/outbox` and reads `data/inbox`.
- **An LLM key is required** for the agent loop, CV tailoring, content plans and
  trend synthesis. Job search, the design studio and the UI work without one.
- **Render's free plan has no persistent disk.** Use Starter or above for
  sessions and data to survive redeploys.
- **Live login needs a stable connection.** noVNC is interactive; the JPEG
  screenshot fallback is there for slow links.

## Project layout

```
freelancer/
  dashboard.py     FastAPI control room, auth, VNC proxy, JSON API
  browser.py       Playwright login sessions, capture, test, composer
  publishers.py    real per-platform publishers (session-based)
  design.py        Pillow design engine
  ads.py           ad briefs, deep links, setup tasks
  social.py        content planning + publishing + login handoff
  search.py        keyless job providers + Tavily + scoring/dedupe
  websearch.py     Tavily + Google News RSS
  ui/              index.html, styles.css, app.js
persona/           profile.yaml, cv_base.md, voice.md  (edit me)
skills/            playbooks the agent loads
tests/             pytest suite (fake LLM, parser tests)
data/              runtime state (gitignored)
Dockerfile         Chromium + Xvfb + x11vnc + noVNC + the app
entrypoint.sh      starts the display stack and uvicorn
render.yaml        Render Blueprint (Docker, disk, env, health check)
```
