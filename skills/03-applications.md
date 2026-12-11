# Skill: Applications

Goal: turn a shortlisted job into a tailored application package.

## Commands
```
python -m freelancer apply <job_id>
python -m freelancer applications list
python -m freelancer applications show <app_id>
```

`apply` does three things:
1. Tailors your CV to the job (truthfully) and renders PDF/HTML/Markdown.
2. Writes a short cover letter in your voice.
3. Either sends the application (only if `AUTO_SUBMIT_APPLICATIONS=true` and a
   recipient email was found) or files an approval task for the human.

## Approvals
If a human must approve or supply a recipient:
```
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve --recipient hr@company.com
python -m freelancer tasks resolve <task_id> --reject
```

Never claim you sent an application unless `applications show` says `submitted`.
