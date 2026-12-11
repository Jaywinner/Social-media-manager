from freelancer.agent import WORKFLOWS, build_agent, build_persona_text, load_playbooks, workflow_prompt


def test_persona_text(settings):
    text = build_persona_text(settings)
    assert "Maya" in text
    assert "Human-in-the-loop" in text


def test_playbooks(settings):
    playbooks = load_playbooks(settings)
    assert "Job search" in playbooks
    assert "social media manager" in playbooks.lower()


def test_build_agent_has_tools(settings):
    agent = build_agent(settings, include_browser=False)
    names = {tool.name for tool in agent.tools}
    assert {"terminal", "file_editor", "task_tracker"}.issubset(names)


def test_workflow_prompts():
    assert "jobs search" in workflow_prompt("job_search")
    assert "inbox check" in workflow_prompt("inbox")
    assert workflow_prompt("custom", message="hello") == "hello"
    assert set(WORKFLOWS).issuperset({"job_search", "inbox", "engage", "daily"})
