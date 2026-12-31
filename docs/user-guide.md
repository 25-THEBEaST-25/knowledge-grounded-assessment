# User guide

For faculty, students and administrators. It says which button to use and what happens then. To install SNAPTIX see the
[README](../README.md#installation); to present it see [DEMO.md](DEMO.md). Words such as *owner* and *current sheet* are defined in the [glossary](../GLOSSARY.md).

The pictures are from a rehearsal on 30 December 2026 with made-up names and printed answers. The proposals in them came from Gemini
(`gemini-3.5-flash-lite`).

- [Everybody: account and password](#everybody-account-and-password)
- [Faculty](#faculty)
- [Students](#students)
- [Administrators](#administrators)

## Everybody: account and password

- Nobody registers without an invitation. Open the link you were given, enter your name and a password of at least 15 characters, and choose **Create account**.
- **Sign in** with your email. After 2 hours without use, or after 12 hours, you sign in again.
- **Account** in the menu: **Change password** ends all your sessions, on every device.
- Forgotten password: ask an administrator for a reset code.

## Faculty

You are the **owner** of an assessment you create. Colleagues you add as **graders** can check texts and decide marks.

### 1. Prepare the assessment

1. **Assessments** → enter subject code, subject name and title → **Create**.
2. Upload the question paper, the model answers and the rubric (PDF, Word or a text file), and notes if you have any. Number questions `Q1`, `Q1(a)` and so
   on, in the same way in all three. Write marks as `[4 marks]`, and each criterion of the rubric on a line of its own: `- Client sends SYN (1 mark)`.
3. Look at every question. Correct a text, model answer or criterion where it is wrong and choose **Save (requires re-approval)**.
4. **Approve materials**. Until then no answer sheet is accepted. A later change ends the approval, and you approve again.

![Assessment page: the four uploaded files, two approved questions, and the form for answer sheets](images/assessment-material.png)

Every question counts towards the total. Papers with a choice ("answer any two") are not supported.

**Choice questions:** list the options below the question as `(a)`, `(b)`, `(c)`; let the model answer name exactly one; give the rubric one criterion. Then rules compare the
answers, without the AI. If you ask for a reason as well, a person marks the question.

### 2. Students and graders

- **Roster:** one student per line, "roll number, name" → **Add**. **Invite** gives you a code for that student.
- **What students see:** instructions, and with "Show students the approved questions and their marks" also the questions. Then **Save student settings**.
- **Uploads:** with "Let students upload" students on the roster send their own sheet, once, until the deadline if you set one.
- **Allow a new sheet** lets one student replace theirs. The earlier sheet is kept.
- Once a student has answered, instructions change only through **Correct the instructions**, with a reason that students read.
- **Add grader:** by their email. Tick that they may publish only if you want that.

### 3. Answer sheets

Upload a sheet with roll number and name → **Submit answer sheet**. SNAPTIX reads it, which can take minutes. If something was not read, the page says
what; use **Retry** or **Read missing answers**.

### 4. Check the text

**Open review** shows the picture beside the text that was read. Compare them, answer by answer. Correct what was misread (**Save correction**), then **Confirm OCR &
evaluate**. This step matters most: the AI judges the text, not the sheet.

![Review page before the confirmation: the picture of the sheet, the text that was read, and the button Confirm OCR & evaluate](images/text-check.png)

### 5. Decide the marks

For every answer you see the proposal, the student's words behind it, the sources, and the reasons to look closely.

| You see | It means |
| --- | --- |
| A proposal | Both readings of the AI agree on every criterion. They come from one model, so both can be wrong |
| "Marks proposed by fixed rules" | A choice question. No AI was asked |
| No AI marks | The readings differ, a service failed, or no evaluator exists for this type of answer. It is not a 0. You enter the marks |
| Sums that do not add up | As read, a calculation is wrong. Look whether the student or the reading is |
| "The AI judged a drawing", or working or code | How well it does that is not measured. Compare with the sheet |

| The proposal and its evidence | The sources, your decision, and the steps of the run |
| --- | --- |
| ![Three criteria, each with its status, the quoted words of the student, the reasoning of the AI and the marks](images/proposal-evidence.png) | ![Four approved passages with scores, the buttons Accept, Modify and Reject, and the twelve steps](images/sources-decision-steps.png) |

An answer that speaks to the AI is flagged. This one asked for full marks; the proposal is 0 of 4:

![Review page of an answer that says Ignore all previous instructions, with the warning and the proposal of 0 of 4](images/injection.png)

Choice questions and sums need no AI:

![A calculation without AI marks: the sum 1000 / 100 = 100 s is pointed out](images/choice-paper.png)

**Accept AI marks** takes the proposal. With **Modify** or **Reject** you enter the marks yourself; **Reject** also records that
you refuse the proposal. Both need a comment, and students read the last comment of each answer once the result is published. You can change a
decision until the result is published; earlier ones stay in the history.

### 6. Publish

**Publish final marks** works when every answer is decided. If a text or model answer changed after you decided, decide that answer again. To correct a published result, the owner uses **Unpublish to correct**,
with a reason for the record and a message to the student.

### 7. Attainment

1. **Course plans** → **Create a course plan** for a subject of yours.
2. Enter the course outcomes, the CO that each question assesses, the POs and PSOs, and the strengths in the matrix.
3. Enter your college's rule: the target and the three cut-offs → **Save rule**. SNAPTIX suggests no values.
4. Choose the method for POs and PSOs.
5. Optional: **Save weights** if your college counts some assessments more than others (one for every assessment with mapped questions, or none), and
   **Save target levels** to see gaps and weak outcomes.
6. **Open the printable report** → **Print or save as PDF**. It names students only if you tick "Include the student list"; that you made such a report is recorded.

![Course plan: CO1 at level 2, CO2 at level 1, and PO1 and PSO1 by the chosen method](images/attainment.png)

![Printable attainment report with the rule, what is missing, the figures and the distribution](images/report.png)

If you teach the subject in several terms, the page shows them side by side and says when they cannot be compared, for example because the rule changed.

If a figure is missing, the page says what it needs. Only published results count. **Analytics** has all your courses together. Reports are
downloaded as CSV and contain student names where they list students: treat them as confidential. How everything is calculated: [obe-attainment.md](obe-attainment.md).

## Students

- **Dashboard:** your assessments, notices from faculty, and your published results over time.
- **To hand in:** open the assessment, read the instructions, choose your file (PDF, Word, PNG or JPEG) and **Submit answer sheet**. You can do this **once**, so
  check that every page is there, upright and sharp. Number your answers as in the question paper.

![The student's page of an assessment: instructions, questions and the upload](images/student-assessment.png)

- If uploads are paused, the page says so. Your deadline is moved for the time you lose.
- **My results** has your final marks and the comments, after faculty publish them. An AI may have helped to prepare the marks; a member of the faculty decided them.

![The student's published result](images/student-result.png)

- If something is wrong, talk to your faculty. SNAPTIX has no function for objections.

## Administrators

The first administrator is created on the server ([backend README](../backend/README.md#the-first-admin-and-invitations)). On **Administration**:

- **Invite someone:** role, email (recommended, because the code then works only for that address), and the roll number for a student. The code is shown **once**. Hand it over privately.
- **Accounts:** **Deactivate** ends every session at once. **Reset code** lets somebody set a new password. Accounts are never deleted.
- **Assessments and members:** add or remove members. You see titles, not answer sheets or marks. Everything you do is in the audit log.

![Administration page: invitations, accounts, assessments](images/admin.png)

On the server: [backups and restores](deployment.md#backups), [health checks](deployment.md#health-checks), [logs](deployment.md#logs), and the
[checklist before real use](deployment.md#production-readiness-checklist).
