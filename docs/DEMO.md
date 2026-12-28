# Local demonstration

The whole workflow with individual accounts, on a **separate, disposable demo database** (`demo.db`, with files in
`demo_storage/`). `scripts/demo.sh` sets that database itself on every command, so the real `snaptix_dev.db`, its
`storage/` folder and any real Qdrant collection are never read or changed. `demo_seed` also refuses any database whose
name does not contain `demo`.

Needs: the backend's virtual environment, `frontend/node_modules`, and `GEMINI_API_KEY` in the root `.env` for step 7.
The sample answer sheet is synthetic **printed** text, not handwriting: it shows the pipeline, not handwriting accuracy.

## Setup (once)

```bash
scripts/demo.sh setup                                   # creates or upgrades demo.db; writes demo_assets/
scripts/demo.sh admin admin@demo.local "Demo Admin"     # asks for a password (15+ characters), never shows it
```

Then start it (and later stop it):

```bash
scripts/start.sh --demo                                 # API :8000 and app :3000 on demo.db, in the background
scripts/stop.sh
```

Open http://localhost:3000/login. Only one SNAPTIX can run at a time: stop the normal one first.

Use Chrome. The first OCR request downloads the PaddleOCR models and is slow: try one sheet before an audience.

Three people take part: the admin, a faculty member and a student. Use a second browser profile (or a private
window) for each, because one browser holds one signed-in session.

## The ten steps

| # | Who | Do | Shows |
| --- | --- | --- | --- |
| 1 | Admin | `/login` with the admin account → `/admin` | Admin login; accounts, invitations, assessments |
| 2 | Admin, then faculty | **Invite someone**: role Faculty, the person's email → copy the link. In the faculty's browser, open it: the code is filled in and removed from the address bar. Name, password → **Create account**. Sign out and sign in again at `/login` | Faculty account creation and login |
| 3 | Faculty | `/faculty/workflow` → subject code, subject name, title → **Create**, then open it. Upload `demo_assets/demo_question_paper.txt`, `demo_model_answers.txt` and `demo_rubric.txt`, check the extracted questions → **Approve materials** | Assessment creation; the creator is its owner |
| 4 | Admin, faculty | Invite a second faculty account as in step 2 (the grader). On the assessment page, **Team** → their email → **Add grader**; tick **may publish** to let them publish | Grader assignment; the grader sees the assessment, uploads are disabled for them |
| 5 | Faculty, student | Step 6 first (the roll number must have a sheet), then **Team** → **Invite a student** with that roll number → open the link in the student's browser → create the account → `/student/workflow` | Student registration and login |
| 6 | Faculty | **Student submissions**: roll number (e.g. `23CS001`), name, choose `demo_assets/demo_answer_sheet.png` | Answer-sheet submission |
| 7 | Faculty | Wait for `NEEDS_REVIEW` → **Open review** → check the text against the page image → **Confirm OCR & evaluate** | OCR, then AI-assisted evaluation only after the text is confirmed |
| 8 | Faculty or grader | Accept or modify each answer (modify needs a comment) | Faculty review and approval; the AI's proposal is kept beside the final mark |
| 9 | Faculty (or a grader allowed to publish) | **Publish final marks** | Result publishing, recorded in the audit log |
| 10 | Student | Reload `/student/workflow` | Only the published, faculty-final marks of this student's own sheet |

Worth showing on the way: a second faculty account cannot open the first one's assessment ("not found"); a grader
without the publish right sees no publish button; the admin sees titles and members but no answer sheet; after
**Deactivate** on `/admin`, that person's open page loses access on the next request.

Optional shortcut for step 3: after the faculty account exists, `scripts/demo.sh owner <faculty email>` creates a
`[DEMO]` assessment with the materials already uploaded, owned by that account; approve it in the app.

## If something goes wrong

| Symptom | Do |
| --- | --- |
| "Not signed in" | The session ended (2 hours idle, 12 at most) or was signed out elsewhere: sign in again |
| Sign-in refused for a while | Too many wrong passwords from this computer: wait the time shown |
| Invitation refused | It expired, was revoked, was used already, or is bound to another email: create a new one |
| Submission `FAILED` | The error is shown honestly; **Retry** |
| An answer shows `EVALUATOR_FAILED` | Gemini was unreachable or the key is missing; **Confirm OCR & evaluate** again, or modify the mark with a comment |
| An answer has no AI marks and shows "the two AI readings differ" | Not a fault: Gemini read it twice and did not agree with itself. Show both readings, then **Modify** with a comment |
| Forgotten demo password | `/admin` → **Reset code** for that account; the admin's own: create another admin with `scripts/demo.sh admin` |

## Starting again

Run `scripts/stop.sh`, then delete `demo.db` and `demo_storage/`. Both hold demo data only; `scripts/demo.sh setup`
creates them again.
