from freelancer.search import DemoJobProvider, ingest_jobs, search_and_ingest


def test_demo_provider():
    provider = DemoJobProvider()
    jobs = provider.search_jobs([], limit=10)
    assert len(jobs) == 5
    assert all(j.title and j.hash for j in jobs)


def test_ingest_dedupe(repo):
    provider = DemoJobProvider()
    jobs = provider.search_jobs([])
    added = ingest_jobs(repo, jobs)
    assert len(added) == 5
    added_again = ingest_jobs(repo, jobs)
    assert added_again == []
    assert len(repo.list_jobs()) == 5


def test_search_and_ingest(repo):
    provider = DemoJobProvider()
    added, total = search_and_ingest(provider, repo, ["social media"], limit=10)
    assert total == 5
    assert len(added) == 5
