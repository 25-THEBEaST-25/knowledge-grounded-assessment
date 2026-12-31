# API reference

Generated from the application by `python -m backend.tests.api_reference`; do not edit it by hand. A test fails when it is out
of date.

- Sign in with `POST /auth/login`. The session is an HttpOnly cookie; every request that changes something also needs the
  `X-CSRF-Token` header with the token that signing in returns. Details: [security.md](security.md).
- "Who" is the kind of account that gets past the door. What a member may then do (view, grade, publish, manage) is checked in
  `backend/app/api/access.py`: the table is in [assessment-workflow.md](assessment-workflow.md).
- Whatever a caller may not know about answers `404`, as if it did not exist. `403`: this kind of account never may. `409`: the
  state changed or does not allow it now. `422`: the request itself is wrong. Errors say in `detail` what happened.
- Fields marked `*` are required.

## Service

| Request | Who | Fields |
| --- | --- | --- |
| `GET /` | anyone | – |
| `GET /health` | anyone | – |
| `GET /health/ready` | anyone | – |

## Accounts

| Request | Who | Fields |
| --- | --- | --- |
| `GET /auth/admin/users` | admin | – |
| `POST /auth/admin/users/{user_id}/activate` | admin | – |
| `POST /auth/admin/users/{user_id}/deactivate` | admin | – |
| `POST /auth/admin/users/{user_id}/reset-code` | admin | – |
| `GET /auth/invites` | admin, faculty | – |
| `POST /auth/invites` | admin, faculty | `role*`, `roll_no`, `email`, `assessment_id`, `expires_in_hours` |
| `POST /auth/invites/{invite_id}/revoke` | admin, faculty | – |
| `POST /auth/login` | anyone | `email*`, `password*` |
| `POST /auth/logout` | signed in | – |
| `GET /auth/me` | signed in | – |
| `POST /auth/password` | signed in | `current_password*`, `new_password*` |
| `POST /auth/register` | anyone | `code*`, `email*`, `name*`, `password*` |
| `POST /auth/reset-password` | anyone | `code*`, `new_password*` |

## Students

| Request | Who | Fields |
| --- | --- | --- |
| `GET /students/me/assessments` | student, own data only | – |
| `GET /students/me/assessments/{assessment_id}` | student, own data only | – |
| `POST /students/me/assessments/{assessment_id}/submissions` | student, own data only | `file*`, `questions_version`, `instructions_version` |
| `GET /students/me/notices` | student, own data only | – |
| `GET /students/me/progress` | student, own data only | – |
| `GET /students/me/results` | student, own data only | – |

## Course plans and analytics

| Request | Who | Fields |
| --- | --- | --- |
| `GET /course-plans` | faculty, own work only | – |
| `POST /course-plans` | faculty, own work only | `subject_id*`, `academic_year`, `semester` |
| `DELETE /course-plans/{plan_id}` | faculty, own work only | – |
| `GET /course-plans/{plan_id}` | faculty, own work only | – |
| `GET /course-plans/{plan_id}/attainment` | faculty, own work only | – |
| `GET /course-plans/{plan_id}/distribution` | faculty, own work only | – |
| `GET /course-plans/{plan_id}/export/{report}` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/mappings` | faculty, own work only | `course_outcome_id*`, `programme_outcome_id*`, `strength*` |
| `PATCH /course-plans/{plan_id}/method` | faculty, own work only | `method*` |
| `POST /course-plans/{plan_id}/outcomes` | faculty, own work only | `code*`, `description*` |
| `DELETE /course-plans/{plan_id}/outcomes/{outcome_id}` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/outcomes/{outcome_id}` | faculty, own work only | `code`, `description` |
| `PATCH /course-plans/{plan_id}/programme` | faculty, own work only | `programme_id*` |
| `GET /course-plans/{plan_id}/programme-attainment` | faculty, own work only | – |
| `POST /course-plans/{plan_id}/programme-outcomes` | faculty, own work only | `code*`, `description*`, `kind*` |
| `DELETE /course-plans/{plan_id}/programme-outcomes/{outcome_id}` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/programme-outcomes/{outcome_id}` | faculty, own work only | `code`, `description`, `kind` |
| `GET /course-plans/{plan_id}/questions` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/questions/{question_id}` | faculty, own work only | `course_outcome_id*` |
| `GET /course-plans/{plan_id}/report` | faculty, own work only | `students` |
| `DELETE /course-plans/{plan_id}/rule` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/rule` | faculty, own work only | `target_percent*`, `level1_percent*`, `level2_percent*`, `level3_percent*` |
| `GET /course-plans/{plan_id}/students` | faculty, own work only | `sort`, `order`, `page`, `page_size` |
| `PATCH /course-plans/{plan_id}/targets` | faculty, own work only | `co_target_level*`, `po_target_level*` |
| `PATCH /course-plans/{plan_id}/term` | faculty, own work only | `academic_year*`, `semester*` |
| `GET /course-plans/{plan_id}/trend` | faculty, own work only | – |
| `GET /course-plans/{plan_id}/weak-outcomes` | faculty, own work only | – |
| `DELETE /course-plans/{plan_id}/weights` | faculty, own work only | – |
| `PATCH /course-plans/{plan_id}/weights` | faculty, own work only | `weights*` |
| `GET /faculty/course-comparison` | faculty, own work only | `academic_year`, `semester`, `page`, `page_size` |
| `GET /faculty/overview` | faculty, own work only | – |
| `GET /programmes` | faculty, own work only | – |
| `POST /programmes` | faculty, own work only | `institution*`, `department*`, `name*` |
| `DELETE /programmes/{programme_id}` | faculty, own work only | – |
| `PATCH /programmes/{programme_id}` | faculty, own work only | `institution`, `department`, `name` |
| `GET /programmes/{programme_id}/attainment` | faculty, own work only | `academic_year`, `semester` |
| `GET /programmes/{programme_id}/export` | faculty, own work only | `academic_year`, `semester` |

## Assessments

| Request | Who | Fields |
| --- | --- | --- |
| `GET /assessments` | member of the assessment | – |
| `POST /assessments` | faculty, own work only | `subject_code*`, `subject_name*`, `title*` |
| `GET /assessments/{assessment_id}` | member of the assessment | – |
| `POST /assessments/{assessment_id}/approve` | member of the assessment | – |
| `GET /assessments/{assessment_id}/audit` | member of the assessment | `limit` |
| `GET /assessments/{assessment_id}/dashboard` | member of the assessment | – |
| `GET /assessments/{assessment_id}/distribution` | faculty, own work only | – |
| `POST /assessments/{assessment_id}/documents` | member of the assessment | `kind*`, `file*` |
| `GET /assessments/{assessment_id}/instructions` | faculty, own work only | – |
| `POST /assessments/{assessment_id}/instructions/corrections` | faculty, own work only | `instructions*`, `reason`, `replacements_until*` |
| `GET /assessments/{assessment_id}/members` | member of the assessment | – |
| `POST /assessments/{assessment_id}/members` | member of the assessment | `email*`, `role*`, `can_publish` |
| `DELETE /assessments/{assessment_id}/members/{user_id}` | member of the assessment | – |
| `GET /assessments/{assessment_id}/student-access` | faculty, own work only | – |
| `PATCH /assessments/{assessment_id}/student-access` | faculty, own work only | `instructions`, `questions_visible`, `student_uploads_open`, `uploads_close_at`, `hide_reason` |
| `GET /assessments/{assessment_id}/students` | faculty, own work only | – |
| `POST /assessments/{assessment_id}/students` | faculty, own work only | `students*` |
| `DELETE /assessments/{assessment_id}/students/{roll_no}` | faculty, own work only | – |
| `DELETE /assessments/{assessment_id}/students/{roll_no}/replacement` | faculty, own work only | – |
| `POST /assessments/{assessment_id}/students/{roll_no}/replacement` | faculty, own work only | `reason`, `closes_at*`, `requested` |
| `POST /assessments/{assessment_id}/submissions` | member of the assessment | `roll_no*`, `student_name`, `file*`, `answers_current_questions` |
| `PATCH /assessments/{assessment_id}/subquestions/{subquestion_id}` | member of the assessment | `text`, `max_marks`, `marks_reason`, `model_answer`, `criteria` |
| `PATCH /assessments/{assessment_id}/term` | member of the assessment | `academic_year*`, `semester*` |

## Answer sheets

| Request | Who | Fields |
| --- | --- | --- |
| `GET /submissions/{submission_id}` | member of the assessment | – |
| `POST /submissions/{submission_id}/confirm-ocr` | member of the assessment | – |
| `POST /submissions/{submission_id}/evaluate` | member of the assessment | `force`, `sync` |
| `GET /submissions/{submission_id}/file` | member of the assessment | – |
| `GET /submissions/{submission_id}/page/{page}` | member of the assessment | – |
| `POST /submissions/{submission_id}/process` | member of the assessment | `evaluate`, `force`, `sync` |
| `POST /submissions/{submission_id}/publish` | member of the assessment | – |
| `POST /submissions/{submission_id}/unpublish` | member of the assessment | `reason*`, `message*` |

## Answers

| Request | Who | Fields |
| --- | --- | --- |
| `POST /responses/{response_id}/review` | member of the assessment | `action*`, `final_marks`, `comment`, `max_marks`, `ai_marks`, `texts_version` |
| `PATCH /responses/{response_id}/text` | member of the assessment | `text*` |

## Standalone tools

| Request | Who | Fields |
| --- | --- | --- |
| `POST /evaluation/evaluate` | faculty, own work only | `question*`, `student_answer*`, `model_answer*`, `rubric*`, `assessment_id`, `question_id` |
| `GET /evaluation/trace/{trace_id}` | faculty, own work only | – |
| `POST /handwritten/evaluate` | faculty, own work only | `questions*`, `image`, `images`, `assessment_id` |
| `POST /handwritten/ocr` | faculty, own work only | `image*`, `assessment_id` |
| `POST /handwritten/segment` | faculty, own work only | `text*`, `expected_question_ids`, `assessment_id` |
| `POST /materials/approve` | faculty, own work only | `assessment_id*`, `document_type*`, `filename*`, `content`, `questions`, `rubric_criteria`, `subject`, `actor` |
| `POST /materials/ingest` | faculty, own work only | `file*`, `kind*`, `assessment_id` |
| `GET /materials/status/{assessment_id}` | faculty, own work only | – |
| `GET /materials/types` | faculty, own work only | – |
