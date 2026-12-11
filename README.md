# Freelance Agent — an autonomous social media manager

An autonomous **freelancer** built on the [OpenHands Software Agent SDK](https://docs.openhands.dev/sdk).
Its first job role is **social media manager**, but the design is role-agnostic.

It has a persona and a CV. It finds relevant roles on the internet, tailors its CV
and cover letter to each one, applies, manages its inbox, and — once it wins a
job — does the work: researching trends, planning content calendars, and (with a
human-approved login) publishing for the client. Anything that needs a human
(logins, CAPTCHAs, approvals, missing details) becomes a task it files and alerts
you about, then continues once you resolve it.

## What it actually does

```
 find jobs ──▶ shortlist ──▶ tailor CV + cover letter ──▶ apply / ask approval
      ▲                                                        │
      │                                                        ▼
  trend research ◀── client engagement ◀── win job ◀──── manage inbox (classify + reply)
      │
      ▼
 content calendar ──▶ approval ──▶ publish (human's logged-in session) ──▶ report
```

- **Job discovery** — live web search (Tavily) or bundled demo postings, de-duplicated.
- **CV tailoring** — truthfully re-frames the base CV for each role, renders PDF + HTML.
- **Applications** — prepares the full package; sends only on approval (or when explicitly allowed).
- **Email** — classifies replies (interview, offer, rejection, client request…), drafts responses, updates application status.
- **Engagements** — turns a won job into a client project with a brand brief and accounts.
- **Social media work** — trend briefs, weekly content calendars with ready-to-post captions, and publishing through the human's own logged-in browser session.
- **Human-in-the-loop** — a task queue with console / webhook / email alerts, plus a web dashboard.

## How it is built (two layers)

1. **Deterministic toolkit** (`freelancer/`) — the agent's *hands*. Pure Python,
   fully unit-tested, exposed as `python -m freelancer ...`. This is where all
   real work happens (search, CVs, email, storage, content, publishing).
2. **Agent layer** (`freelancer/agent.py` + `skills/`) — the agent's *brain*. An
   OpenHands SDK `Agent` with a persona, playbooks and tools (terminal, file
   editor, task tracker, browser). It decides what to do and drives the toolkit.

This split keeps the risky, stateful logic testable and predictable, while the
LLM handles judgement: which jobs fit, how to phrase a cover letter, what to post.

## Quickstart

```bash
pip install -r requirements.txt
pip install -e .                 # gives you the `freelancer` command

cp .env.example .env             # set LLM_API_KEY (and TAVILY_API_KEY for live search)
export $(grep -v '^#' .env | xargs)

python -m freelancer init
python -m freelancer jobs search --provider demo
python -m freelancer jobs shortlist <job_id>
python -m freelancer apply <job_id>            # tailors CV + cover letter
python -m freelancer tasks list                 # see what needs you
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com
```

Run the whole autonomous loop once, or continuously:

```bash
python -m freelancer agent run --workflow daily
python -m freelancer daemon --interval 3600      # hourly, or --once for cron
python -m freelancer dashboard --port 8000       # human-in-the-loop UI
```

> **Zero-config demo:** with `SEARCH_PROVIDER=demo` and `EMAIL_DELIVERY=file`,
> everything runs offline (bundled jobs, `.eml` files instead of real email).
> Only the LLM is required.

## Configuration

All settings are environment variables (see `.env.example`) or an optional
`config.yaml`. Secrets are only ever read from the environment.

| Variable | Purpose | Default |
|---|---|---|
| `LLM_MODEL` / `LLM_API_KEY` / `LLM_BASE_URL` | Any OpenAI-compatible model | — |
| `SEARCH_PROVIDER` | `tavily`, `demo`, or `file` | `tavily` |
| `TAVILY_API_KEY` | Live web search for jobs + trends | — |
| `EMAIL_DELIVERY` | `file` (no creds) or `smtp` | `file` |
| `SMTP_*` / `IMAP_*` | Real email send/read | — |
| `AUTO_SUBMIT_APPLICATIONS` | Send applications without approval | `false` |
| `AUTO_REPLY_EMAILS` | Send safe email replies without approval | `false` |
| `AUTO_POST` | Actually publish to social platforms | `false` |
| `ALERT_WEBHOOK_URL` / `ALERT_EMAIL_TO` | Where human-task alerts go | — |

## Command reference

| Command | What it does |
|---|---|
| `init`, `status`, `config` | Set up, summarise, inspect config |
| `persona show` / `persona cv` | Your profile / master CV |
| `jobs search / list / show / shortlist` | Discover and triage roles |
| `apply <job_id>` | Tailor CV + cover letter; send or escalate |
| `applications list / show` | Track applications |
| `inbox check / list` | Fetch, classify, draft replies |
| `tasks list / show / add / resolve` | The human-in-the-loop queue |
| `engagements add / list / show / accept / connect / login` | Client projects + account handoff |
| `trends <engagement_id>` | Live trend brief + recommendations |
| `social plan / show / publish` | Content calendars and publishing |
| `agent run --workflow …` | The autonomous agent (`job_search`, `inbox`, `engage`, `daily`, `custom`) |
| `daemon`, `dashboard` | Scheduler and web UI |

## Human-in-the-loop

The agent never fakes autonomy on things only a human can do. When it needs you it
files a `HumanTask` (`login_handoff`, `approval`, `missing_info`, `captcha`,
`account_creation`, `manual_apply`, …) and alerts you via the console, a webhook,
and/or email. Resolve it and the agent continues:

```bash
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com
```

## Social media management & the login handoff

The agent does **not** create accounts or handle passwords. You log in yourself;
the agent operates the account from your saved browser session:

```bash
# On a desktop, capture a session interactively:
python -m freelancer engagements login <engagement_id> --platform instagram

# On a headless server, capture a Playwright storage_state on your machine and attach it:
python -m freelancer engagements connect <engagement_id> --platform instagram --state storage_state.json
```

Publishing is gated: `social publish` files an approval task, and only posts for
real when `AUTO_POST=true` **and** a connected session exists. Otherwise it runs as
a dry run so nothing is posted by accident. Real posting uses per-platform
selectors you configure in `social_platforms` (see `freelancer/config.py`).

## Safety & guardrails

- All irreversible actions (apply, reply, post) are **approval-gated by default**.
- Account creation, passwords and CAPTCHAs are **always** human.
- CV tailoring is instructed to be truthful and never invent experience.
- Secrets live only in the environment; the database and logs contain none.

## Testing

```bash
python -m pytest -q
```

The suite runs the real toolkit against a deterministic fake LLM — no network,
no live model. It covers storage, CV rendering (incl. PDF), search de-dupe,
applications, email triage, content planning/publishing, the human-task queue,
the CLI, and agent construction.

## Honest limitations

- Live social posting depends on each platform's UI and your configured selectors;
  selectors break when sites change. The safe default (dry run + approval) is
  intentional.
- Live job search quality depends on the search provider; the demo provider uses
  bundled sample postings so the system is useful with zero setup.
- The agent is a productivity tool, not a replacement for your judgement on
  legal, contractual, or brand-risk decisions.

## Project layout

```
freelancer/        toolkit + agent + CLI + daemon + dashboard
persona/           profile.yaml, cv_base.md, voice.md  (edit me)
skills/            playbooks the agent loads
tests/             pytest suite (fake LLM)
data/              runtime state (gitignored)
```
