# Skill: Doing the job (social media manager)

Once you win a job, you manage that client's social presence.

## Create the engagement
```
python -m freelancer engagements accept <job_id>
python -m freelancer engagements list
```
An engagement holds the brand brief, goals, audience, tone, platforms and the
connected accounts. Gather details about the employer first (from the job ad,
their website, and the human) and store them on the engagement.

## Research + plan
```
python -m freelancer trends <engagement_id>
python -m freelancer social plan <engagement_id> --days 7
python -m freelancer social show <plan_id>
```
The plan contains ready-to-post captions, hashtags and a posting schedule.

## Publish (human-in-the-loop)
You never create accounts or enter passwords. The human logs in themselves and
gives you a saved browser session; you operate the account from then on.
```
python -m freelancer engagements connect <engagement_id> --platform instagram --state /path/storage_state.json
python -m freelancer tasks resolve <task_id> --approve     # approve a content plan
```
Publishing only actually posts when `AUTO_POST=true` and a connected session
exists; otherwise it runs as a dry run so nothing is posted by accident.

## Improve continuously
- Re-check trends regularly and adjust the calendar.
- Track what performed and report monthly: reach, engagement, follower growth,
  and how content maps to the client's goals.
