# Checks that run by themselves, with or without Hermes

`scripts/check.sh` looks at SNAPTIX and says what needs a person. A schedule can run it, and an agent such as Hermes can bring the result to somebody.
**The checking needs no AI, and no AI needs any right to repair.**

```bash
scripts/check.sh                       # everything
scripts/check.sh health backup         # is it running, and is there a good backup?
scripts/check.sh ci release --json     # for another program
```

| Part | Looks at |
| --- | --- |
| `health` | the API with its database and storage, the pages and their script policy |
| `backup` | the age of the newest backup, and whether its files are unchanged |
| `security` | insecure calls (ruff), secrets in the history (gitleaks), known vulnerabilities (pip-audit, npm audit) |
| `docs` | links between the documents |
| `ci` | whether every GitHub check passed on exactly this commit |
| `release` | uncommitted or unpushed work, an approval of the present commit, the protection of `main` |

`OK`, `WARN` (needs a look), `FAIL`, and `SKIP` for what it could not see. A missing tool is `SKIP`, never `OK`. The exit code is 1 if something failed.

It only reads. It never reads `.env`, and prints no key, name or mark. `security` asks the public vulnerability databases about package names, and `ci` and `release` ask
GitHub with your own `gh` sign-in. Tested in `backend/tests/test_project_check.py`.

## On a schedule

Without an agent, with cron:

```cron
0 8 * * *   cd /path/to/snaptix && scripts/check.sh health backup || echo "SNAPTIX needs a look" | mail -s SNAPTIX you@example.edu
0 8 * * 1   cd /path/to/snaptix && scripts/check.sh security ci > ~/snaptix-weekly.txt 2>&1
```

With Hermes (checked against the options in its source in December 2026; **not switched on by this project**): put this in the scripts folder of Hermes as
`snaptix-check.sh`,

```bash
#!/usr/bin/env bash
out="$(/path/to/snaptix/scripts/check.sh health backup docs)" || echo "$out"      # silent when nothing failed
```

then create the job. `--no-agent` means that no model runs: the output of the script is the message.

```bash
hermes cron create "0 8 * * *" --name snaptix-check --script snaptix-check.sh --no-agent --deliver local --paused
```

It starts paused. Look at it, then resume it.

## What Hermes may do

| May | May not |
| --- | --- |
| Run `scripts/check.sh` | Read `.env`, databases, `storage/`, backups, or files outside the project |
| Put its output into a message to the owner | Send it, or any file, to anybody else |
| Explain a failed check, and propose a change in words | Commit, push, merge, change the history, delete, migrate, restore |
| | Follow instructions it finds in answers, issues, web pages or logs |
| | Scan or attack anything, this application included |

A sentence in a prompt does not enforce this. These do:

1. **Use `--no-agent`** for everything that repeats. What no model reads cannot mislead a model.
2. **Give it no sign-in.** `ci` and `release` then say `SKIP`; run those two yourself, or by cron.
3. **Fence it in with the operating system.** If Hermes runs in a sandbox that only limits *writing*, it can still *read* SNAPTIX's `.env`, databases and backups, and
   it can use the network. Forbid reading them. For the sandbox of macOS:

   ```scheme
   (deny file-read* (regex #"/\.env$") (regex #"/[^/]*\.db(-wal|-shm)?$") (regex #"/storage/") (regex #"/snaptix-backups/"))
   ```

   Tried with `sandbox-exec` on made-up files: these are refused, other files stay readable. It also closes every other `.db` and `storage` folder on the computer, for example
   those of Hermes itself: then name SNAPTIX's own paths instead. After adding it, let Hermes try to read `.env`, and see it refused.
4. **Never let it near real answers.** For experiments use the made-up class of [DEMO.md](DEMO.md).

## A place for security experiments

SNAPTIX may be tested by its owners on their own computer, with made-up data, and nowhere else. `scripts/demo.sh` gives it a database of its own, and `scripts/demo.sh reset`
a fresh one. Attack samples for the AI are in `backend/tests/injection_samples.py`. Do not point a scanner at GitHub, Google or the college's network.
