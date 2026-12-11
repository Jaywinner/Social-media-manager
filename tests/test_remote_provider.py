from freelancer.search import RemoteJobProvider, _strip_html, parse_linkedin_jobs

LINKEDIN_HTML = """
<ul>
<li>
  <div class="base-card">
    <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/social-media-manager-at-acme-123?refId=abc"></a>
    <div class="base-search-card__info">
      <h3 class="base-search-card__title">Social Media Manager</h3>
      <h4 class="base-search-card__subtitle"><a href="#">Acme</a></h4>
      <span class="job-search-card__location">Remote</span>
      <time class="job-search-card__listdate" datetime="2026-01-01">1 day ago</time>
    </div>
  </div>
</li>
<li>
  <div class="base-card">
    <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/content-strategist-at-globex-456"></a>
    <div class="base-search-card__info">
      <h3 class="base-search-card__title">Content Strategist</h3>
      <h4 class="base-search-card__subtitle"><a href="#">Globex</a></h4>
      <span class="job-search-card__location">Lisbon, Portugal</span>
    </div>
  </div>
</li>
</ul>
"""


def test_parse_linkedin_jobs():
    jobs = parse_linkedin_jobs(LINKEDIN_HTML)
    assert len(jobs) == 2
    first = jobs[0]
    assert first.title == "Social Media Manager"
    assert first.company == "Acme"
    assert first.location == "Remote"
    assert first.remote is True
    assert first.source == "linkedin"
    assert "linkedin.com/jobs/view" in first.url
    assert first.posted_at == "2026-01-01"
    assert jobs[1].remote is False


def test_strip_html_removes_tags_and_entities():
    assert _strip_html("<p>Hello&nbsp;<b>world</b></p>") == "Hello world"


def test_remotive_mapping():
    provider = RemoteJobProvider()
    job = provider._from_remotive(
        {
            "title": "Social Media Manager",
            "company_name": "Acme",
            "candidate_required_location": "Worldwide",
            "salary": "$60k",
            "url": "https://example.com/job",
            "description": "<p>Own our channels.</p>",
            "tags": ["social media"],
            "publication_date": "2026-01-01",
        }
    )
    assert job.title == "Social Media Manager"
    assert job.company == "Acme"
    assert job.source == "remotive"
    assert job.description == "Own our channels."
    assert job.remote is True
    assert job.url == "https://example.com/job"
    assert job.salary == "$60k"


def test_jobicy_mapping():
    provider = RemoteJobProvider()
    job = provider._from_jobicy(
        {
            "jobTitle": "Content Strategist",
            "companyName": "Globex",
            "jobGeo": "Remote",
            "annualSalaryMin": 50000,
            "annualSalaryMax": 70000,
            "salaryCurrency": "USD",
            "url": "https://example.com/j2",
            "jobExcerpt": "<p>Plan content.</p>",
            "jobIndustry": "Marketing",
            "jobLevel": "Senior",
            "pubDate": "2026-01-02",
        }
    )
    assert job.title == "Content Strategist"
    assert job.company == "Globex"
    assert job.salary == "USD 50000-70000"
    assert job.tags == ["Marketing", "Senior"]
    assert job.description == "Plan content."


def test_arbeitnow_mapping():
    provider = RemoteJobProvider()
    job = provider._from_arbeitnow(
        {
            "title": "Social Media Manager (m/w/d)",
            "company_name": "Horn Druck",
            "location": "Berlin",
            "remote": False,
            "url": "https://www.arbeitnow.com/view/social-media-manager-1",
            "description": "<p>Own Meta ads.</p>",
            "tags": ["Marketing"],
            "created_at": 1700000000,
        }
    )
    assert job.title == "Social Media Manager (m/w/d)"
    assert job.company == "Horn Druck"
    assert job.source == "arbeitnow"
    assert job.remote is False
    assert job.description == "Own Meta ads."
    assert job.posted_at == "1700000000"


def test_relevance_uses_title_not_description():
    provider = RemoteJobProvider()
    good = provider._from_remotive({"title": "Social Media Manager", "description": "x"})
    bad = provider._from_remotive(
        {"title": "Account Executive", "description": "marketing content brand social media"}
    )
    assert provider._relevant(good) is True
    assert provider._relevant(bad) is False


def test_relevance_rejects_generic_marketing_titles():
    provider = RemoteJobProvider()
    for title in (
        "Marketing Demand Generation Manager, Europe",
        "Field Marketing Associate",
        "Head of Design Growth",
        "Sales and Marketing Manager",
        "Brand Agent (m/w/d)",
    ):
        job = provider._from_remotive({"title": title, "description": "x"})
        assert provider._relevant(job) is False, title
    for title in (
        "Social Media Manager (m/w/d)",
        "Community Manager - Gaming",
        "Content Strategist",
        "Affiliate Influencer Marketing Manager*in",
    ):
        job = provider._from_remotive({"title": title, "description": "x"})
        assert provider._relevant(job) is True, title
