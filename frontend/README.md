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

## Connecting to the backend

The live workflow pages call the backend with role API keys. Enter them in the **connection bar**:

- `/faculty/workflow`: the faculty key (`FACULTY_API_KEY`) and a reviewer name.
- `/student/workflow`: the student key (`STUDENT_API_KEY`) and a roll number.

The values are stored in this browser's `localStorage` (`snaptix.conn.v1`). This is suitable for local
demonstration only.

## Routes: live data vs. demo data

| Route | Data |
| --- | --- |
| `/faculty/workflow`, `/faculty/workflow/[id]`, `/faculty/workflow/[id]/review/[sid]` | **Live backend**: the 12-step assessment workflow |
| `/student/workflow` | **Live backend**: published results only |
| `/faculty/evaluate` | Standalone `POST /handwritten/evaluate` tool (needs the faculty key) |
| `/faculty/assessments` | Earlier browser-local flow: assessments stored in `localStorage`, evaluated with `/handwritten/evaluate` |
| `/faculty/materials` | Standalone `/materials/*` ingestion |
| `/faculty`, `/faculty/analytics`, `/faculty/reports`, `/faculty/students`, `/faculty/settings` | Sample dataset, labelled **"Demo data"** |
| `/student`, `/student/results`, `/student/feedback`, `/student/learning-gaps`, `/student/assessments`, `/student/profile` | Sample dataset, labelled **"Demo data"** |
| `/roadmap` | What is implemented vs. planned |

The dashboards and analytics use `app/lib/demoData.ts` through `app/lib/repository.ts`. They are not connected
to the database yet; OBE analytics is planned for a later phase.

## Code layout

```
app/
  faculty/          Faculty portal pages
  student/          Student portal pages
  roadmap/          Implemented vs. planned
  components/       AppShell, sidebar, connection bar, ui/ kit
  lib/
    workflowApi.ts  Client for the live workflow API (/assessments, /submissions, /responses, /students)
    api.ts          Client for the standalone /handwritten and /materials endpoints
    repository.ts   Read layer over the demo dataset and browser-local assessments
    demoData.ts     Sample dataset
```

`SETUP_INSTRUCTIONS.md` in this folder is an earlier setup guide, kept for reference.
