# When something goes wrong

For whoever runs SNAPTIX. Before real students use it, fill in the names; without them this plan does not work.

| Role | Person | Reached by |
| --- | --- | --- |
| Decides and informs (owner) | *to be named* | |
| Works on the server | *to be named* | |
| Data protection contact of the college | *to be named* | |

## First, in every case

1. **Write down** the time and what was seen. Take no screenshots of names or marks into chats.
2. **Stop the harm**: the table below. If in doubt, `scripts/stop.sh`; nothing is lost by it.
3. **Keep the evidence** before repairing: copy the logs, and make a backup with `scripts/backup.sh`. Delete nothing.
4. **Tell** the owner. If personal data may have been seen by others, tell the college's data protection contact the same day: laws set short limits,
   and the college decides whether students and authorities must be told.

## What to do

| What happened | At once | Then |
| --- | --- | --- |
| **A password or session was stolen** | An administrator deactivates the account: every session ends | Read what the account did in the audit log. Reset code, reactivate |
| **An administrator's account was stolen** | Another administrator deactivates it. If there is none: stop SNAPTIX | Check all accounts and invitations it made |
| **The Gemini key leaked** | Delete the key in Google's console and make a new one | Look at its usage there. Put the new one into `.env`, never into Git |
| **A key or a student's data got into Git** | Make it worthless (new key). Do not rewrite the history on your own: copies remain | The repository's owner decides about cleaning, together with everybody who has a copy |
| **A student saw another's result** | Unpublish the result | Find out how: wrong roll number on a sheet, or a fault. For a fault stop SNAPTIX |
| **Marks were changed that nobody decided** | Stop SNAPTIX, back up | Compare the audit log and the reviews with the backup before. Do not restore over it |
| **A harmful file was uploaded** | Do not open it. Note the submission | Switch on ClamAV; scan the computers that opened it |
| **An answer convinced the AI** | Decide the answer by hand | Look at other answers with the same words. Add the wording to `backend/tests/injection_samples.py` |
| **Gemini is down or refuses** | Nothing: answers wait for a person, and no mark is made up | Go on without the AI ([DEMO.md](DEMO.md)) |
| **Data is gone or damaged** | Stop SNAPTIX | [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md) |
| **A known vulnerability is reported** | `scripts/check.sh security`; is the affected part used? | Update in a branch, run all tests, note it in [security.md](security.md#dependency-versions) |

Where to look: `scripts/check.sh health`; the logs in `.run/` or of the containers; `GET /assessments/{id}/audit` for one assessment.

## Afterwards

Within a week, without blame: what happened, when it was noticed, what stopped it, which test or check would have noticed it earlier. Then write that test.

**Not practised yet.** Only the [restore](DATABASE_RECOVERY.md#how-often-this-was-tried) was tried. Practise "a session was stolen" and "the key leaked" once
before the first real course.
