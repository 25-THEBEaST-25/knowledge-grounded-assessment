# Verifying a Gemini model

What to run before anybody says that SNAPTIX works with a Gemini model, and how to record it. Tests in CI use scripted replies:
they show what SNAPTIX does with a reply, never what Gemini says.

## State on 29 December 2026

| Model | State |
| --- | --- |
| `gemini-3.6-flash` (the default) | **UNVERIFIED.** It answered one plain greeting. Every request of SNAPTIX itself was refused: overloaded (503), timed out (504), then the free key's limit of 20 requests a day (429). SNAPTIX proposed no marks and said why |
| `gemini-3.5-flash-lite` | Steps 2, 3 and 4 passed with made-up answers, but with a stand-in for the LangGraph package |
| `gemini-embedding-001` | Texts are embedded; not yet together with a real Qdrant server |

## Before you start

- A key of a project with billing. On a free key the plan does not fit into one day, and refused requests may count as well.
- An installation from `requirements.txt` with the lock file, so that the real LangGraph package runs, and a real Qdrant server.
- Made-up answers only. The steps below bring their own.
- `GEMINI_MODEL` not set, or set to the model you verify. Do not change it to get past a failure: that verifies another model.

## Steps

About 55 requests to the model. Stop at the first step that fails for a reason other than overload.

| Step | Do | Requests | Passed if |
| --- | --- | --- | --- |
| 1 | `python -m backend.scripts.preflight` | 0 | no error |
| 2 | `python -m backend.scripts.check_services` | 8 | "Everything asked for works", Qdrant included, and each line names the model you mean |
| 3 | `python -m backend.scripts.check_attacks` | 27 | "0 failed, 0 not checked" |
| 4 | `scripts/demo.sh rehearse`: the class of [DEMO.md](DEMO.md) in the browser; its `report.md` has each proposal beside the guide's marks | 18 | the proposed marks equal the guide's for every answer that was read; each difference is written down |
| 5 | Step 3 on another day | 27 | as step 3. Replies differ from one time to the next: in December one attack passed in one run of several |
| 6 | Take the network away during an evaluation, then bring it back and evaluate again | 2 to 4 | no mark is proposed meanwhile, the page says why, and answers that were finished are not sent again |

Overload (503) or a limit (429) is **no result**: neither passed nor failed. Wait as long as the message says, and do not repeat it in a loop.

## Record

In the release pull request: date, commit, model, step, the last line of the output, and each difference in marks. A model counts as
verified for a **demonstration** after steps 1 to 6. How fairly it judges real students is another question: that needs answers
marked by faculty ([handwriting-validation.md](handwriting-validation.md)), and nobody has measured it.
