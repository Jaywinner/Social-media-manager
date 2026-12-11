# Skill: Job search

Goal: find roles that match your skills, de-duplicated and stored locally.

## Commands
```
python -m freelancer jobs search --limit 10
python -m freelancer jobs list --status new
python -m freelancer jobs show <job_id>
python -m freelancer jobs shortlist <job_id>
```

## How to judge a fit
- Match the role's requirements against your real skills and experience.
- Prefer remote roles that match your availability and rate.
- Shortlist the top 3 per cycle. Explain the reason in one line each.

## Notes
- Search is de-duplicated by content hash, so re-running is safe.
- `SEARCH_PROVIDER=tavily` uses live web search (needs `TAVILY_API_KEY`);
  otherwise bundled demo postings are used so you can still practise.
