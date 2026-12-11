# Skill: Email

Goal: keep your inbox under control and respond professionally.

## Commands
```
python -m freelancer inbox check
python -m freelancer inbox list
python -m freelancer tasks list
python -m freelancer tasks resolve <task_id> --approve      # send the draft reply
```

`inbox check` fetches new mail, classifies it (recruiter reply, interview invite,
offer, rejection, job alert, client request, spam) and drafts a reply in your
voice. Drafts are filed for approval unless `AUTO_REPLY_EMAILS=true`.

## Status changes
- Interview invite -> application `interview`, job `interviewing`.
- Offer -> application `offer`, job `offer` (consider creating an engagement).
- Rejection -> application `rejected`, job `rejected`.

Report status changes and any replies awaiting approval with task ids.
