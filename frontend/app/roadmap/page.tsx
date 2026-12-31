import Link from "next/link";
import { ArrowLeft, CheckCircle2, Circle } from "lucide-react";
import { PageTitle } from "../components/PageTitle";
import { Card, CardBody, CardHeader } from "../components/ui/Card";

const IMPLEMENTED = [
  {
    title: "Database-backed assessment workflow",
    detail: "Assessments, materials, answer sheets, evaluations, reviews and results are stored in PostgreSQL (SQLite for local development), with Alembic migrations. Faculty work at /faculty/workflow; students start at /student.",
  },
  {
    title: "Faculty material ingestion and approval",
    detail: "Question papers, model answers, rubrics and reference material (PDF, DOCX, TXT, images) are split into questions and rubric criteria for faculty to review and edit. Nothing is used until faculty approve it.",
  },
  {
    title: "Retrieval over approved material (RAG)",
    detail: "Approved material is embedded with Gemini and stored in Qdrant. Retrieval is limited to the same assessment and question, and sources are cited. If Qdrant is unavailable, this is shown rather than hidden.",
  },
  {
    title: "Handwritten OCR and question mapping",
    detail: "PaddleOCR extracts answer sheets (PDF, Word, PNG, JPEG). Answers are mapped to questions with OCR and mapping confidence and page/region references; low confidence is flagged for review.",
  },
  {
    title: "Faculty OCR confirmation",
    detail: "Evaluation cannot start until faculty have checked, and if necessary corrected, the extracted text.",
  },
  {
    title: "Evidence-based Gemini evaluation for text answers",
    detail: "Gemini reports, for each rubric criterion, whether it is satisfied and quotes the evidence. It does not assign marks. Student text is treated as untrusted data.",
  },
  {
    title: "Two AI readings and a consensus judge",
    detail: "Gemini reads each answer twice, separately, and fixed rules compare the readings. If any criterion differs, no marks are proposed and faculty decide with both readings side by side. Two readings by one model are not two independent examiners: agreement does not prove that a judgement is right.",
  },
  {
    title: "LangGraph evaluation workflow",
    detail: "Each answer is evaluated by a graph of steps with a validated state. Missing evidence, a failed or differing reading and low confidence each take their own path, and every run records its steps. No step decides or publishes: a person does.",
  },
  {
    title: "Drawings, if the college switches it on",
    detail: "Off by default, because it sends pictures of answers to Gemini. The AI says what it sees for each criterion, and such an answer always goes to a person. How well it judges drawings has not been measured.",
  },
  {
    title: "Choice questions by fixed rules; maths and code if switched on",
    detail: "The chosen option is compared with the model answer without the AI; an unclear one goes to a person. The AI reads mathematical working and code only if the college switches it on, and such an answer always goes to a person. How well it judges them has not been measured.",
  },
  {
    title: "Deterministic rubric scoring and confidence policy",
    detail: "Marks are calculated in Python from the approved rubric, with maxima and partial-credit rules enforced. Low confidence, missing rubrics and evaluator failures force faculty review.",
  },
  {
    title: "Faculty review, publishing and student access",
    detail: "Faculty accept, modify or reject every answer before results can be published. Students see only published, faculty-final marks. Every action is recorded in an audit trail.",
  },
  {
    title: "Course plans and CO attainment",
    detail: "For each subject, faculty enter course outcomes, the CO-PO/PSO matrix, the CO each question assesses and their college's attainment rule. Each CO then has a level with its student counts, calculated from published results only. No rule values are suggested.",
  },
  {
    title: "PO and PSO attainment and class results",
    detail: "Calculated from the CO levels by one of two formulas that faculty choose; none is preset. For one course, and over a faculty member's own courses of a programme. Distribution of results, students of a course, courses side by side, and CSV reports.",
  },
  {
    title: "Weights, target levels, weak outcomes, trends and a printable report",
    detail: "Faculty may weigh assessments and enter target levels; then every outcome has its gap, and weak ones are listed with the figures behind them. Terms of a subject stand side by side, with a warning where they cannot be compared. No value is suggested.",
  },
  {
    title: "Individual accounts and safe failure handling",
    detail: "Invite-only accounts for admins, faculty and students, with database-backed sessions. Each assessment has owners and graders; students see only their own published results. Gemini, OCR, Qdrant and storage failures are recorded and recoverable, never replaced with invented results.",
  },
  {
    title: "Standalone handwritten evaluation tool",
    detail: "The earlier one-sheet pipeline (OCR, segmentation, one Gemini call per question with server-side score clamping) remains available at /faculty/evaluate.",
  },
  {
    title: "Dashboards on live data",
    detail: "Every page reads the assessment database through the API. The prototype pages with a sample dataset have been removed.",
  },
  {
    title: "Automated tests and CI",
    detail: "Backend test suite, PostgreSQL migration check, and frontend lint and build run on every push and pull request to main.",
  },
];

const ROADMAP = [
  {
    title: "Attainment across faculty members, and surveys",
    detail: "Not built. Faculty see only their own courses; a view of a whole programme needs a role that is not decided. Only direct attainment, from assessments, is calculated.",
  },
  {
    title: "Running code and checking algebra",
    detail: "Not built. A student's code is never run, and only plain sums are calculated again.",
  },
  {
    title: "Single sign-on",
    detail: "Accounts are invite-only, and codes are handed over by the person who creates them, or emailed where a mail server is configured. College single sign-on is not built yet.",
  },
  {
    title: "Validation on genuine handwriting",
    detail: "OCR accuracy and confidence thresholds have not yet been validated against a real, faculty-labelled handwriting set.",
  },
];

export default function RoadmapPage() {
  return (
    <div className="min-h-screen bg-slate-50 px-6 py-10">
      <PageTitle of="Roadmap and status" />
      <main className="mx-auto max-w-4xl">
        <Link href="/" className="mb-6 flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-700">
          <ArrowLeft size={15} /> Back to SNAPTIX
        </Link>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Implemented vs. Planned</h1>
        <p className="mt-2 max-w-2xl text-sm text-slate-600">
          SNAPTIX&apos;s long-term design includes attainment across a whole programme and evaluators for every kind of
          answer. This page exists so that distinction is never blurred in a demo: what follows is graded
          honestly against what actually runs today.
        </p>

        <Card className="mt-8">
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-emerald-700">
                <CheckCircle2 size={18} /> Implemented
              </span>
            }
          />
          <CardBody className="space-y-4">
            {IMPLEMENTED.map((item) => (
              <div key={item.title}>
                <p className="text-sm font-semibold text-slate-800">{item.title}</p>
                <p className="text-sm text-slate-600">{item.detail}</p>
              </div>
            ))}
          </CardBody>
        </Card>

        <Card className="mt-6">
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-violet-700">
                <Circle size={18} /> Next phase / roadmap
              </span>
            }
          />
          <CardBody className="space-y-4">
            {ROADMAP.map((item) => (
              <div key={item.title}>
                <p className="text-sm font-semibold text-slate-800">{item.title}</p>
                <p className="text-sm text-slate-600">{item.detail}</p>
              </div>
            ))}
          </CardBody>
        </Card>
      </main>
    </div>
  );
}
