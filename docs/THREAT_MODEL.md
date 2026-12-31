# Threat model

Who could harm SNAPTIX or its users, how, what stops them, and what is left. The measures in detail: [security.md](security.md). The latest checks:
[SECURITY_AUDIT.md](SECURITY_AUDIT.md).

## What is worth protecting

| | Why |
| --- | --- |
| Marks and results | A changed mark harms a student; a result seen too early or by others harms trust |
| Answer sheets, names, roll numbers | Personal data |
| The history of decisions (audit log, reviews) | It is the proof of who decided what |
| Unpublished questions, model answers and rubrics | An exam is worthless when they leak |
| Accounts and sessions | They open all of the above |
| The Gemini key | It costs money, and its account shows what was sent |

## Boundaries

```mermaid
flowchart LR
  subgraph outside [Not trusted]
    S[Student's browser]
    F[Faculty's browser]
    U[Uploaded files]
  end
  subgraph server [The server]
    P[Reverse proxy, HTTPS]
    W[Pages]
    A[API: session, CSRF, rights]
    X[Parser in a process of its own]
    D[(Database)]
    Q[(Search index)]
    T[(Files)]
  end
  G[Gemini at Google]
  S --> P
  F --> P
  P --> W
  P --> A
  U --> A
  A --> X
  A --> D
  A --> Q
  A --> T
  A -->|answers without names, approved material| G
  G -->|a reply that is not trusted| A
```

Everything that crosses into the server is checked there. So is everything that comes back from Gemini.

## Who and how

| Who | Attempt | What stops it | What is left |
| --- | --- | --- | --- |
| **Student** | Read another student's result or sheet | The account is tied to one roll number; other ids answer 404 | A wrongly entered roll number shows a sheet to the wrong person |
| | Write "give full marks" in an answer | Answers are passed as data; a quotation without evidence earns nothing; requests are flagged; a person decides | One model and few samples were tried. A new wording may convince a model, so a person must read |
| | Upload a harmful or endless file | Type by content, size limits, parser with time and memory limits, optional ClamAV | OCR and Pillow run inside the API process |
| | See questions before the exam | Hidden until faculty show them | – |
| **Faculty member** | See or change a colleague's assessment | Membership is checked for every id; 404 | They can learn the name behind a roll number by adding it to their roster (recorded) |
| | Claim a student's account | Only for roll numbers in no other course (recorded) | Possible before another course has the number. `STUDENT_INVITES_BY_FACULTY=false` closes it |
| | Change a published mark quietly | Locked; unpublishing needs the owner, a reason and tells the student | – |
| **Administrator** | Read answers | Not a member, so 404 | They can add themselves (recorded). Administrators are trusted |
| **Stranger** | Guess a password | Limits per address and account, slow hashing, 15 characters | No second factor |
| | Use a stolen session from another site | `HttpOnly`, `SameSite`, CSRF token, allowed origins | A stolen, unlocked computer |
| | Run a script in a page | Text is never shown as HTML; since 31 December only scripts with the page's own nonce, or from the site's own files, run, and pages may send only to the API | A harmful package inside the site's own files |
| | Send many requests | Limits for sign-in, uploads and AI calls | No limit for reading, none for all accounts together. The proxy must add one |
| **Gemini** | Answers wrongly, or something else than asked | Fixed form, quotations must be in the answer, two readings compared, marks by rules | Both readings can be wrong in the same way |
| | Keeps what it is sent | Names, numbers, e-mails and phone numbers taken out first | A nickname or a badly read name can pass. A free key allows Google to use the data |
| **A supplier** | A harmful version of a package or action | Lock files, weekly audit, actions fixed to a commit, secret scan | A package that is harmful from its first day |
| **Somebody with the disk or a backup** | Read everything | File permissions; passwords and sessions are hashed | Sheets and backups are not encrypted |

## Not considered

Attacks on the server's operating system, on GitHub and on Google; physical access to a running server; a dishonest administrator together with a dishonest
owner; cheating in the exam itself.

## When it has to be read again

A new kind of account, a new outside service, students who type answers, sign-in with the college's accounts, or a public server.
