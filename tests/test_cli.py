import json

from freelancer.cli import main
from tests.conftest import PROJECT_ROOT


def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("FREELANCER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FREELANCER_ROOT", str(PROJECT_ROOT))
    monkeypatch.setenv("SEARCH_PROVIDER", "demo")


def test_cli_init_and_search(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert main(["init"]) == 0

    assert main(["jobs", "search", "--provider", "demo", "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out[out.index("{"):])
    assert data["added"] == 5

    assert main(["jobs", "list", "--json"]) == 0
    out = capsys.readouterr().out
    jobs = json.loads(out)
    assert len(jobs) == 5

    assert main(["status", "--json"]) == 0


def test_cli_tasks(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert main(["tasks", "add", "--kind", "other", "--title", "Test task"]) == 0
    capsys.readouterr()  # discard the alert banner printed by "tasks add"
    assert main(["tasks", "list", "--json"]) == 0
    out = capsys.readouterr().out
    tasks = json.loads(out)
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Test task"


def test_cli_engagements(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert main(["engagements", "add", "--company", "Acme", "--platforms", "instagram,linkedin"]) == 0
    capsys.readouterr()  # discard the "Created engagement" line
    assert main(["engagements", "list", "--json"]) == 0
    out = capsys.readouterr().out
    engs = json.loads(out)
    assert len(engs) == 1
    assert engs[0]["company"] == "Acme"
