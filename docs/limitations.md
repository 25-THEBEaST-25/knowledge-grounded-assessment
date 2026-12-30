# Known limitations and future enhancements

What SNAPTIX cannot do or has not shown, what that means in use, and what would change it. Technical details:
[assessment-workflow.md](assessment-workflow.md#known-limitations-and-technical-debt), [security.md](security.md#remaining-risks) and
[obe-attainment.md](obe-attainment.md#7-limits).

## Not measured

| Limit | What it means | What would change it |
| --- | --- | --- |
| **Accuracy on handwriting** | Nobody knows how often handwriting is read wrongly. A person compares every text with the picture | Consented sheets of several writers with a typed copy, and the [benchmark](handwriting-validation.md) |
| **Fairness and agreement with faculty** | The proposals were compared with a guide for a few easy, made-up answers only | A few hundred answers marked by at least two faculty members, who do not see the proposals |
| **Time saved** | Checking a proposal may take as long as marking | A timed comparison with the same sheets |
| **The default model** `gemini-3.6-flash` | It judged two answers and was overloaded for two others. The full demonstration ran with `gemini-3.5-flash-lite` | The [six steps](gemini-verification.md#steps), with a key that has billing |
| **Drawings, calculations and code** | Off by default; a person marks them. Four drawings were tried by hand, calculations and code never | Marked examples of each kind, then a decision whether to switch them on |
| **Confidence limits 0.90 and 0.75** | Engineering values. "High candidate" does not mean "probably right" | Calibration against marks given by faculty |
| **Many users at once** | Measured on one computer only ([performance.md](performance.md)) | A load test on the server that will be used |
| **Screen readers** | Keyboard use and narrow screens are tested, a screen reader is not | A test with people who use one |

## Not built

| Limit | What it means | Possible next step |
| --- | --- | --- |
| Papers with a choice ("answer any two") | Every approved question counts, so such a paper gives wrong totals. **Do not use them** | Question groups with a rule for which answers count |
| Two readings come from one model | A mistake made in both passes the comparison | A second model from another provider, measured against the first |
| A rubric that was used cannot be replaced | A mistake in it is corrected answer by answer, with a comment | Versions of rubrics |
| Attainment is direct and for the own courses | No surveys, no figures across faculty members | First a decision of the college: who may see what |
| No sign-in with the college account, no second factor | Accounts come from invitations | The college's identity provider |
| The audit log has no page | It is read through the API | A page for the owner and the administrator |
| Students cannot type answers | They hand in a file | A form for each question; it would also need no OCR |

## Operation

| Limit | What it means | Possible next step |
| --- | --- | --- |
| One server process, jobs inside it | A restart ends running work. It can be started again, and finished answers stay | A job queue, and an owner for each claim |
| Files are not encrypted and have no end date | Anyone with access to the server's disk can read them | Disk encryption, and a retention rule by the college |
| Never run on a public server | `deploy/` was tried on one computer | A trial by the [checklist](deployment.md#production-readiness-checklist) |
| CI tests PostgreSQL 16, `deploy/compose.yml` starts 17 | Migrations and row locks are not tested on 17 | A CI run on 17, or 16 in both |
| No outside security review | All checks were made by the project itself | A review by somebody independent |
| Answers go to an outside service | Name and number are taken out by rules, which can miss a nickname or a badly read name | A contract and consent, or a model on the own server |

## Priorities

1. **Measure before building.** A study with handwriting and two examiners decides whether the rest is worth it.
2. Verify the default model completely.
3. An independent review of the code and of security.
4. A job queue and rubric versions, before several courses use it.
5. The new functions above, in the order faculty ask for them.
