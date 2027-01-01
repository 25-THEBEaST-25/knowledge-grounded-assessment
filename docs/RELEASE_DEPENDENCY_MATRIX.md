# Release dependency matrix

1 January 2027. The open pull requests, how they depend on each other, and the exact order to merge them. Verified against live GitHub state and the git graph on commit `b13c774`.

## The short version

The whole development narrative (#57–#83) is **already contained in `feat/completion`** (`b13c774`) — each of those branches is an ancestor of it. So the path to `main` is a three-step train, not twenty-eight merges:

```
#90  docs/evidence-sync-b13c774  ->  feat/completion        (merge FIRST)
#85  feat/completion             ->  release/candidate-1    (merge SECOND; +42 commits)
#84  release/candidate-1         ->  main                   (merge THIRD;  +186 commits)
```

- `feat/completion` is 42 ahead of `release/candidate-1`, 0 behind.
- `release/candidate-1` is 186 ahead of `main`, 0 behind.
- After #90 merges into `feat/completion`, #85 carries the corrected docs into `release/candidate-1`, and #84 carries the lot into `main`.

No merge happens without the [independent review](review-guide.md) and the owner's approval, and `main` must be [protected](release-checklist.md#2-protect-main-repository-owner-once) first.

## Classification of every open PR

| PR | Branch → base | Kind | How to treat it |
| --- | --- | --- | --- |
| #90 | `docs/evidence-sync-b13c774` → `feat/completion` | Docs only | Review, then merge **first** |
| #85 | `feat/completion` → `release/candidate-1` | Code + docs (the whole project) | Merge **second**, after review |
| #84 | `release/candidate-1` → `main` | Rollup of #57–#83 | Merge **third**, after `main` is protected |
| #57–#63 | `fix/*` → `main` | Code (foundational fixes) | Review as narrative; content already in the train |
| #65–#74, #78, #81, #83 | `safety/*` (stacked) | Code (student-protection rules) | Review as narrative; content already in the train |
| #76, #77, #79, #80, #82 | `feat/*` (stacked) | Code (LangGraph, visual, attainment, hardening, real-service checks) | Review as narrative; content already in the train |
| #64 | `integration/open-prs-57-to-63` → `main` | **Draft, "[Do not merge]"** | **Must not be merged.** Close once #84 lands |
| #75 | `integration/remaining-issues` → … | **Draft** integration helper | Do not merge; close once the train lands |

## Dependency graph of the stacked narrative

Each branch is based on the one below it (`->` means "based on / merges into"):

```
safety/release-fixes (#83) -> safety/question-numbers (#81) -> safety/shared-material-store (#78)
feat/real-service-checks (#82) -> feat/release-hardening (#80) -> feat/programme-attainment (#79)
   -> feat/visual-evaluation (#77) -> feat/langgraph-evaluation (#76) -> integration/remaining-issues (#75, draft)
safety/shared-material-store (#78) -> safety/choice-papers-note (#74) -> safety/release-decisions (#73)
   -> safety/older-routes-empty-answers (#71) -> safety/question-maximum (#70) -> safety/ai-proposals (#69)
   -> safety/replacement-sheets (#68) -> safety/instruction-versions (#67) -> safety/upload-pause (#66)
   -> safety/student-notices (#65) -> integration/open-prs-57-to-63 (#64, draft) -> fix/* (#57–#63) -> main
```

Because every one of these is an ancestor of `feat/completion`, the reviewer can **review the narrative PR by PR** but the team **merges through the train** (#90 → #85 → #84). Merging the stacked PRs bottom-up into their own bases is an alternative only if the team wants granular first-parent history; it is not required and adds risk of conflicts.

## Mergeability and CI (gate PRs, 1 January 2027)

| PR | Mergeable | CI |
| --- | --- | --- |
| #90 | MERGEABLE / CLEAN | green (CI run 53104286729, 7 jobs) |
| #85 | MERGEABLE / CLEAN | green (runs 53015149423 / 53015149457 / 53015149413) |
| #84 | MERGEABLE / CLEAN | green (run 52496495990 on the rc1 tip) |

CI being green does **not** mean a PR is approved. Check each stacked PR's own CI at review time; this table covers only the three gate PRs.

## Human-gated / must-not rules

- Do not merge #84, #85 or #90 without the independent review and the owner's approval; never self-approve.
- Do not merge #64 or #75 (drafts / integration helpers); close them once the train lands.
- Do not push to `main`, force-push, rewrite history, or delete these branches.
- Protect `main` before the first merge into it.

Full human action list: [FINAL_HANDOVER.md](FINAL_HANDOVER.md#exact-remaining-human-actions). Merge steps: [release-checklist.md](release-checklist.md#5-merge).
