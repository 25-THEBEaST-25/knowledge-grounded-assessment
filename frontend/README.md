# SNAPTIX Frontend (Next.js)

The faculty and student portals for SNAPTIX. Built with Next.js 16 (App Router), React 19, TypeScript 5 and
Tailwind CSS 4. For the overall project, see the [root README](../README.md); for the architecture, see
[docs/architecture.md](../docs/architecture.md#2-frontend-architecture).

## Prerequisites

- Node.js 20.9 or later (required by Next.js 16; CI uses Node 22) and npm
- The backend running for the live workflow pages: see [backend/README.md](../backend/README.md)

## Setup and run

```bash
cd frontend
npm install
npm run dev          # http://localhost:3000
```

`setup-and-run.sh` (macOS/Linux) and `setup-and-run.bat` (Windows) run the same two npm commands.

If the backend is not at `http://localhost:8000`, create `frontend/.env.local`:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

## Scripts

| Command | Purpose |
| --- | --- |
| `npm run dev` | Development server on port 3000 (`npm run dev -- -p 3001` for another port) |
| `npm run lint` | ESLint |
| `npx tsc --noEmit` | TypeScript type check |
| `npm run build` | Production build |
| `npm run start` | Serve the production build |
| `npm run test:e2e` | Browser tests in `e2e/`; see [Testing](../README.md#testing) |

## Signing in

Everyone signs in with their own account at `/login` (`app/lib/session.ts`). Requests are sent with
`credentials: "include"`, so the browser attaches the HttpOnly session cookie, which no script can read; writes also
carry the CSRF token, which is kept in memory only. The backend must list this app's origin in `CORS_ORIGINS`
(default `http://localhost:3000`).

| Page | For |
| --- | --- |
| `/login` | Sign in; then admins go to `/admin`, faculty to `/faculty/workflow`, students to `/student/workflow` |
| `/register` | Create an account with an invitation code (or the link, which fills it in) |
| `/reset-password` | Set a new password with a reset code from an admin |
| `/account` | Profile, password change, sign out |
| `/admin` | Admins: invitations, accounts, reset codes, owners and graders of each assessment |

There is no API key to enter. Versions before accounts kept a shared key in `localStorage` (`snaptix.conn.v1`); the
app deletes it on load.

## Routes

Every page reads the database through the API. The prototype pages built on a sample dataset were removed.

| Route | Data |
| --- | --- |
| `/` | Sign in, or go to the signed-in account's portal | **Live backend** (`/auth/me`) |
| `/faculty` | Redirects to `/faculty/workflow` | — |
| `/faculty/workflow`, `/faculty/workflow/[id]`, `/faculty/workflow/[id]/review/[sid]` | **Live backend**: the 12-step assessment workflow |
| `/faculty/workflow` (cards) | **Live backend** (`/faculty/overview`): assessments, answer sheets waiting for a person, published results and their average. Counted again when the page opens, when its tab is shown again and after creating an assessment; if they cannot be loaded, the rest of the page still works |
| `/faculty/course-plans` | **Live backend**: the account's course plans, and creating one for a subject |
| `/faculty/course-plans/[id]` | **Live backend**: one course plan: CO, PO and PSO attainment, term and programme, course outcomes, the CO of each question, the attainment rule, POs/PSOs and the matrix, distribution, students and CSV reports. Only its owner can open it |
| `/faculty/analytics` | **Live backend**: the account's programmes and courses side by side |
| `/faculty/evaluate` | Standalone `POST /handwritten/evaluate` tool (on an assessment you own) |
| `/student` | **Live backend**: the student's dashboard: assessments, published results, and the percentage of each published result and of its questions |
| `/student/workflow` | **Live backend**: published results only, question by question |
| `/login`, `/register`, `/reset-password`, `/account`, `/admin` | **Live backend**: accounts and administration |
| `/roadmap` | What is implemented vs. planned |

The course plan page never fills in or suggests a value for the attainment rule, and shows a level only when the server
calculated one: "Rule not set", "No question is mapped" and "No data yet" are different from level 0. PO and PSO attainment is
calculated only after faculty chose a method; neither is preselected.

The menu comes from the signed-in account's role: faculty, student or admin. Below the `md` breakpoint it opens as a
drawer.

## Code layout

```
app/
  faculty/          Faculty portal pages
  student/          Student portal pages
  roadmap/          Implemented vs. planned
  components/       AppShell, sidebar, session bar, account and admin panels, course-plan/ cards, ui/ kit
  lib/
    session.ts      Sign-in, the session's CSRF token, /auth calls
    workflowApi.ts  Client for the live workflow API (/assessments, /submissions, /responses, /students)
    coursePlans.ts  Client for course plans, attainment and reports (/course-plans)
    analytics.ts    Client for programmes and the comparison of courses
    api.ts          Client for the standalone /handwritten endpoint
```

