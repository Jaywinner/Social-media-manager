# AGENTS.md — repository guide

This repository builds an autonomous **freelance agent** whose first job role is
**social media manager**. It is built on the OpenHands Software Agent SDK.

## Architecture (two layers)

1. **Deterministic toolkit** (`freelancer/`) — the agent's "hands". Pure Python,
   fully unit-tested, no LLM required for most of it. Exposed as a CLI:
   `python -m freelancer ...`.
2. **Agent layer** (`freelancer/agent.py`, `skills/`) — the agent's "brain". An
   OpenHands SDK `Agent` with a persona, playbooks (skills) and tools
   (terminal, file editor, task tracker, browser). It drives the toolkit.

The LLM is accessed two ways, both from the same config:
- Toolkit LLM calls use `freelancer/llm.py` (`OpenAICompatibleClient`).
- The autonomous loop uses the SDK `Agent`/`Conversation`.

## Key files

- `freelancer/config.py` — env/config loading, derived paths, guardrails.
- `freelancer/models.py` — pydantic domain models (Job, Application, HumanTask,
  Engagement, ContentPlan, EmailMessage, PostLog).
- `freelancer/storage.py` — SQLite repository (JSON blob + indexed columns).
- `freelancer/persona.py`, `freelancer/cv.py` — persona, CV tailoring, PDF/HTML.
- `freelancer/search.py` — job providers (Tavily / file / demo) + dedupe.
- `freelancer/apply.py` — application package + approval/escalation.
- `freelancer/email_client.py`, `freelancer/email_triage.py` — email + triage.
- `freelancer/social.py`, `freelancer/trends.py` — content planning, publishing,
  trend research, login handoff.
- `freelancer/human.py` — human-in-the-loop task queue + alerts.
- `freelancer/agent.py` — SDK agent builder + workflow prompts.
- `freelancer/daemon.py`, `freelancer/dashboard.py` — scheduler + web UI.
- `freelancer/cli.py` — the CLI (entry point `freelancer` / `python -m freelancer`).
- `persona/`, `skills/` — editable identity, CV, voice and playbooks.

## Commands

```bash
# install
pip install -r requirements.txt      # or: pip install -e ".[dev]"
pip install -e .                     # provides the `freelancer` console script

# test (no network / no live LLM; uses a deterministic fake LLM)
python -m pytest -q

# run
python -m freelancer init
python -m freelancer jobs search --provider demo
python -m freelancer jobs shortlist <job_id>
python -m freelancer apply <job_id>
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@acme.com
python -m freelancer engagements accept <job_id>
python -m freelancer trends <engagement_id>
python -m freelancer social plan <engagement_id> --days 7
python -m freelancer social publish <plan_id>
python -m freelancer agent run --workflow daily
python -m freelancer daemon --once
python -m freelancer dashboard --port 8000
```

## Conventions & gotchas

- Runtime state lives in `data/` (gitignored): SQLite DB, generated CVs,
  outbox/inbox `.eml`, browser storage states, logs.
- **Safety default**: `AUTO_SUBMIT_APPLICATIONS`, `AUTO_POST`,
  `AUTO_REPLY_EMAILS` all default **false**. The agent prepares work and files a
  `HumanTask`; a human approves via `tasks resolve`. Never create accounts,
  enter passwords, or bypass logins.
- Publishing uses a Playwright `storage_state` the human captured after logging
  in themselves. The agent never sees passwords.
- `build_llm` prefixes `openai/` for litellm when a custom `LLM_BASE_URL` is set
  (litellm needs a provider prefix). The toolkit client does **not** use
  litellm, so it sends the raw model name.
- `run_agent` sets `PYTHONPATH`/`FREELANCER_ROOT`/`FREELANCER_DATA_DIR` so the
  agent's terminal tool can run `python -m freelancer` regardless of cwd.
- In this environment a live model is reachable via the local agent-server:
  `SESSION_API_KEY` + `OH_INTERNAL_SERVER_URL` (model `openhands_Default`).
- Tests use `tests/conftest.py::route_llm` (a fake LLM router) — do not call a
  real model in tests.

## Style

- Minimal, focused changes; keep modules small and typed.
- No secrets in code or logs; secrets only via env.
- Add tests for behavior in the toolkit; the agent layer is declarative.
