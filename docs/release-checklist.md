# Release checklist

How a release gets from pull requests to `main`, and what must be true at each step. Copy the list into the release pull request
and tick it there. How to run SNAPTIX for real users is in [deployment.md](deployment.md); how to review it in [review-guide.md](review-guide.md).

A green CI run is a condition, not a proof: [testing.md](testing.md#what-passing-tests-do-not-show) says what no test shows.

## 1. Before the review

- [ ] The release branch is chosen, and its exact commit is written in the release pull request. After a new commit, start again here.
- [ ] CI is green **on that commit**: `static`, `backend`, `backend-postgres (16)`, `backend-postgres (17)`, `migrations`, `frontend`, `e2e` (`scripts/check.sh ci release`). The PostgreSQL steps check how many tests ran.
- [ ] `Known vulnerabilities` and `Real services` are green on it, or each exception is explained.
- [ ] The branch contains all of `main` and merges without a conflict:
  `git merge-base --is-ancestor origin/main origin/<branch> && echo contains main`
- [ ] No secret and no student data in the changes: `git diff origin/main...origin/<branch>` and its list of new files.
- [ ] Known defects and limits are listed in the pull request.

## 2. Protect `main` (repository owner, once)

GitHub → Settings → Branches (or Rules) → `main`:

- [ ] Require a pull request with one approving review; dismiss it when new commits are pushed.
- [ ] Require the checks `static`, `backend`, `backend-postgres (16)`, `backend-postgres (17)`, `migrations`, `frontend` and `e2e`.
- [ ] No force pushes, no deletion, and no exception for administrators.

## 3. The review (somebody who did not write the code)

- [ ] They follow [review-guide.md](review-guide.md) and approve **the exact commit**. An approval by the author, or by an AI, does
  not count.
- [ ] Every open question for the owner is answered in the pull request.

## 4. Rehearsal with the real services

- [ ] `python -m backend.scripts.check_services` ends with "Everything asked for works". CI cannot do this for Gemini: it has no key.
- [ ] `python -m backend.scripts.check_attacks` ends with "0 failed, 0 not checked" for the model that will be used.
- [ ] The model that will be used is verified ([gemini-verification.md](gemini-verification.md)). The default model is not, yet.
- [ ] The key belongs to a project **with billing**. Google's [terms](https://ai.google.dev/gemini-api/terms) say not to send personal
  information on a free key, and that people may read what is sent.
- [ ] The key's daily limit covers the planned number of answers, twice ([DEMO.md](DEMO.md#the-day-before)).
- [ ] `scripts/demo.sh rehearse` passes, and a person has gone through the whole demonstration ([DEMO.md](DEMO.md)) once.

## 5. Merge

- [ ] **One** release pull request to `main`, with a **merge commit**. Not a squash: it would give every commit a new identity, and the
  pull requests built on them would conflict.
- [ ] Do not merge the first pull requests of the stack one at a time: #57 to #63 all start from `main`, change the same files and
  conflict with each other. #64 already holds them with the conflicts solved, and everything later is built on it.
- [ ] CI is green on `main` after the merge.
- [ ] Tag it: `git tag -a v<version> <merge commit> -m "..."`, then push the tag.
- [ ] GitHub marks pull requests to `main` as merged by itself. Close the others with a link to the release, but only if
  `git merge-base --is-ancestor <their head> origin/main` succeeds.
- [ ] Pull requests that are not in the release: change their base to `main`. Their difference must stay the same.

## 6. Upgrade an installation

- [ ] `scripts/stop.sh`, then `scripts/backup.sh`: it must end with a verified backup.
- [ ] Rehearse the upgrade on a **copy** ([deployment.md](deployment.md#moving-data-from-before-accounts)).
- [ ] `pip install -r backend/requirements.txt -c backend/requirements.lock`, `npm ci`, `npm run build`.
- [ ] `alembic -c backend/alembic.ini upgrade head`, then `python -m backend.scripts.preflight`.
- [ ] `python -m backend.app.cli check-marks` and `check-results`: both only read. A person settles what they list.
- [ ] Approve assessments with reference documents again, so that their contacts leave the index.
- [ ] Start it, sign in, and open one assessment, one answer sheet and one published result.

## 7. Going back

1. Stop SNAPTIX.
2. Restore the backup of step 6 to a new place ([deployment.md](deployment.md#restoring)). **Do not downgrade the schema**: that deletes
   what the newer tables hold, for example student notices below `0009` and course plans below `0014`.
3. Run the earlier version on the restored copy.
4. On GitHub, revert the merge commit in a pull request of its own.

What was entered after the upgrade is not in the backup. Decide with faculty how to enter it again.

## For real students

A release for a demonstration needs none of this; real marks need all of it: the
[production readiness checklist](deployment.md#production-readiness-checklist), a measured accuracy on real handwriting
([handwriting-validation.md](handwriting-validation.md)), the institution's consent to send answers to Google, and a decision on
how long answer sheets are kept.
