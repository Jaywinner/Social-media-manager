"""The autonomous agent layer, built on the OpenHands Software Agent SDK.

The deterministic ``freelancer`` CLI is the agent's "hands"; this module gives
it a "brain": an OpenHands ``Agent`` with a persona, playbooks (skills) and
tools (terminal, file editor, task tracker, browser).  The agent runs bounded
workflows (job search, inbox triage, engagement work) and can also take a free
form instruction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .persona import load_persona

PERSONA_TEMPLATE = """You are {name}, {headline}.

You are an autonomous freelancer with your own identity, CV and skills. You find
work, tailor your CV to each role, apply, manage your inbox, and once you win a
job you do the work as a social media manager for that client.

Operating principles:
- Be truthful. Never invent experience, metrics, clients, or results that are not
  in your CV. Only re-frame facts you actually have.
- Be useful and concise. Prefer concrete actions and real command output.
- You act through the `python -m freelancer` command-line toolkit. Use it for job
  search, CV tailoring, applications, email and social planning. Inspect real
  output; never fabricate command results.
- Human-in-the-loop is sacred. You cannot create social accounts, enter a
  password, solve a CAPTCHA, or take an irreversible external action alone. When
  you need a human, file a task with `python -m freelancer tasks add ...` and
  report it clearly. You never guess a password or bypass a login.
- Publish and apply safely. By default you prepare everything and ask a human to
  approve. Only submit/publish automatically when configuration explicitly
  allows it.
- When you finish, summarise what you did, what you found, and what now needs the
  human (with task ids).

Your details:
{profile}
"""


@dataclass
class AgentRunResult:
    text: str
    conversation: Any = None
    events: list[Any] = field(default_factory=list)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


def build_persona_text(settings: Settings) -> str:
    persona = load_persona(settings.profile_path)
    profile = (
        f"Name: {persona.name}\nHeadline: {persona.headline}\nLocation: {persona.location}\n"
        f"Skills: {', '.join(persona.skills)}\nServices: {', '.join(persona.services)}\n"
        f"Availability: {persona.availability}\nRate: {persona.hourly_rate}\n"
    )
    return PERSONA_TEMPLATE.format(name=persona.name, headline=persona.headline, profile=profile)


def load_playbooks(settings: Settings) -> str:
    if not settings.skills_dir.exists():
        return ""
    parts = ["# Playbooks (skills)\n"]
    for path in sorted(settings.skills_dir.glob("*.md")):
        parts.append(f"\n<!-- skill: {path.name} -->\n{path.read_text()}\n")
    return "\n".join(parts)


def build_llm(settings: Settings):
    from pydantic import SecretStr

    from openhands.sdk import LLM

    if not settings.llm_api_key:
        raise RuntimeError("No LLM credentials configured (set LLM_API_KEY / OPENAI_API_KEY).")
    model = settings.agent_model or settings.llm_model
    # litellm needs a provider prefix for a custom OpenAI-compatible endpoint.
    if settings.llm_base_url and "/" not in model:
        model = f"openai/{model}"
    return LLM(
        model=model,
        api_key=SecretStr(settings.llm_api_key),
        base_url=settings.llm_base_url,
    )


def build_agent(settings: Settings, *, include_browser: bool = True):
    from openhands.sdk import Agent, Tool
    from openhands.sdk.context import AgentContext
    from openhands.tools.file_editor import FileEditorTool
    from openhands.tools.task_tracker import TaskTrackerTool
    from openhands.tools.terminal import TerminalTool

    tools = [
        Tool(name=TerminalTool.name),
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
    ]
    if include_browser:
        try:
            from openhands.tools.browser_use import BrowserToolSet

            tools.append(Tool(name=BrowserToolSet.name))
        except Exception:
            pass

    return Agent(
        llm=build_llm(settings),
        tools=tools,
        persona=build_persona_text(settings),
        agent_context=AgentContext(system_message_suffix=load_playbooks(settings)),
    )


def _extract_text(conversation: Any) -> str:
    state = getattr(conversation, "state", None)
    events = list(getattr(state, "events", []) or [])
    try:
        from openhands.sdk.event import MessageEvent
    except Exception:
        return ""
    for event in reversed(events):
        if isinstance(event, MessageEvent) and getattr(event, "source", "") == "agent":
            message = getattr(event, "llm_message", None)
            content = getattr(message, "content", None) or []
            texts = []
            for block in content:
                text = getattr(block, "text", None)
                if text:
                    texts.append(text)
            if texts:
                return "\n".join(texts)
    return ""


def _prepare_env(settings: Settings) -> None:
    """Make ``python -m freelancer`` resolvable from the agent's terminal tool."""
    import os

    root = str(settings.root)
    existing = os.environ.get("PYTHONPATH", "")
    paths = [p for p in existing.split(os.pathsep) if p]
    if root not in paths:
        paths.insert(0, root)
    os.environ["PYTHONPATH"] = os.pathsep.join(paths)
    os.environ.setdefault("FREELANCER_ROOT", root)
    os.environ.setdefault("FREELANCER_DATA_DIR", str(settings.data_dir))


def run_agent(
    settings: Settings,
    prompt: str,
    *,
    workspace: str | Path | None = None,
    max_iterations: int | None = None,
    include_browser: bool = True,
) -> AgentRunResult:
    """Run one agent conversation and return its final message."""
    from openhands.sdk import Conversation

    _prepare_env(settings)
    agent = build_agent(settings, include_browser=include_browser)
    conversation = Conversation(
        agent=agent,
        workspace=str(workspace or settings.root),
        max_iteration_per_run=max_iterations or settings.max_agent_iterations,
        stuck_detection=True,
    )
    try:
        conversation.send_message(prompt)
        conversation.run()
        return AgentRunResult(text=_extract_text(conversation), conversation=conversation)
    except Exception as exc:  # pragma: no cover - live agent path
        return AgentRunResult(text="", conversation=conversation, error=str(exc))


# ---------------------------------------------------------------------------
# Workflow prompts
# ---------------------------------------------------------------------------
_CLI = "python -m freelancer"

WORKFLOWS: dict[str, str] = {
    "job_search": f"""Run one job-search cycle as yourself.

Steps:
1. `{_CLI} jobs search --limit 10` to discover new roles.
2. `{_CLI} jobs list --status new` and review each role against your skills.
3. Shortlist the 3 best fits: `{_CLI} jobs shortlist <job_id>`.
4. For each shortlisted job, prepare an application: `{_CLI} apply <job_id>`.
5. `{_CLI} tasks list` and report any human tasks that were created.

Report: new roles found, which you shortlisted and why, which applications were
prepared, and exactly what needs the human now (with task ids). Use real command
output; do not invent jobs or results.""",
    "inbox": f"""Triage your inbox.

1. `{_CLI} inbox check` to fetch and classify new email and draft replies.
2. `{_CLI} inbox list` to review what came in.
3. `{_CLI} tasks list` to see replies awaiting approval.

Report: what arrived, how you classified it, any application status changes
(interviews, offers, rejections), and which replies need human approval.""",
    "engage": f"""Advance your client engagements.

1. `{_CLI} engagements list` to see active engagements.
2. For each active engagement: `{_CLI} trends <engagement_id>` for a trend brief.
3. `{_CLI} social plan <engagement_id> --days 7` to build next week's calendar.
4. `{_CLI} tasks list` to report what needs the human (login handoffs, approvals).

Report: the trend insights, the content plan highlights, and the human tasks.
Never attempt to create accounts or enter passwords yourself.""",
    "daily": f"""Run your daily autonomous routine.

1. `{_CLI} inbox check`.
2. `{_CLI} jobs search --limit 10` then shortlist the best 3 with `{_CLI} jobs shortlist <id>`.
3. Prepare applications for shortlisted jobs: `{_CLI} apply <job_id>`.
4. Advance active engagements: `{_CLI} engagements list`, then trends and content plans.
5. `{_CLI} tasks list`.

Finish with a short daily briefing: opportunities found, actions taken, and a
numbered list of what needs the human, each with its task id.""",
}


def workflow_prompt(name: str, **kwargs: Any) -> str:
    if name == "custom":
        return kwargs.get("message", "")
    template = WORKFLOWS.get(name)
    if template is None:
        raise ValueError(f"Unknown workflow: {name}. Choose from {sorted(WORKFLOWS)} or 'custom'.")
    return template.format(**kwargs) if kwargs else template
