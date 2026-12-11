from freelancer.human import AlertManager, HumanTaskService
from freelancer.models import HumanTaskKind


class RecordingChannel:
    def __init__(self):
        self.sent = []

    def send(self, task):
        self.sent.append(task)


def test_create_notifies_and_resolves(repo):
    channel = RecordingChannel()
    svc = HumanTaskService(repo, AlertManager([channel]))

    task = svc.create(kind=HumanTaskKind.LOGIN_HANDOFF, title="Log in to Instagram", detail="Need session")
    assert channel.sent and channel.sent[0].id == task.id
    assert len(svc.list_open()) == 1
    assert svc.is_resolved(task.id) is False

    svc.resolve(task.id, {"ok": True})
    assert svc.is_resolved(task.id) is True
    assert svc.list_open() == []


def test_no_notify(repo):
    channel = RecordingChannel()
    svc = HumanTaskService(repo, AlertManager([channel]))
    svc.create(kind=HumanTaskKind.OTHER, title="quiet", notify=False)
    assert channel.sent == []
