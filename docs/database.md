# Database reference and ER diagrams

Generated from the models (`backend/app/db/models.py`) by `python -m backend.tests.schema_reference`; do not edit it by hand. A test
fails when it is out of date. What the tables are for, and the rules the schema enforces, is in
[architecture.md](architecture.md#4-database-layer-and-important-entities).

- Every table has a UUID `id` and `created_at`; the diagrams leave them out.
- `||--o{` one to many; `|o--o{` the same, but the reference may be empty; `||--o|` and `|o--o|` at most one.
- A table of another group is shown without its columns.

34 tables.

## Accounts

```mermaid
erDiagram
    users |o--o| students : "user_id"
    users ||--o{ sessions : "user_id"
    assessments |o--o{ invites : "assessment_id"
    users ||--o{ invites : "created_by"
    users |o--o{ invites : "used_by"
    users ||--o{ password_resets : "user_id"
    users ||--o{ password_resets : "created_by"
    users {
        string name
        string email UK
        string role
        string password_hash
        boolean is_active
        datetime password_changed_at
        datetime last_login_at
    }
    students {
        string roll_no UK
        string roll_key UK
        string name
        uuid user_id FK
    }
    sessions {
        uuid user_id FK
        string token_hash UK
        datetime last_seen_at
        datetime expires_at
        datetime revoked_at
        string user_agent
    }
    invites {
        string code_hash UK
        string role
        string roll_no
        uuid assessment_id FK
        uuid created_by FK
        datetime expires_at
        datetime used_at
        uuid used_by FK
        datetime revoked_at
        string email
    }
    password_resets {
        uuid user_id FK
        string code_hash UK
        uuid created_by FK
        datetime expires_at
        datetime used_at
        datetime revoked_at
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `users` | `password_hash`, `password_changed_at`, `last_login_at` | – |
| `students` | `roll_key`, `user_id` | `user_id` → `users` (set null) |
| `sessions` | `revoked_at` | `user_id` → `users` (cascade) |
| `invites` | `roll_no`, `assessment_id`, `used_at`, `used_by`, `revoked_at`, `email` | `assessment_id` → `assessments` (set null), `created_by` → `users` (restrict), `used_by` → `users` (restrict) |
| `password_resets` | `used_at`, `revoked_at` | `user_id` → `users` (restrict), `created_by` → `users` (restrict) |

## Assessment and its material

```mermaid
erDiagram
    subjects ||--o{ assessments : "subject_id"
    assessments ||--o{ assessment_members : "assessment_id"
    users ||--o{ assessment_members : "user_id"
    users |o--o{ assessment_members : "added_by"
    assessments ||--o{ documents : "assessment_id"
    assessments ||--o{ questions : "assessment_id"
    questions ||--o{ subquestions : "question_id"
    subquestions ||--o| model_answers : "subquestion_id"
    documents |o--o{ model_answers : "source_document_id"
    subquestions ||--o| rubrics : "subquestion_id"
    documents |o--o{ rubrics : "source_document_id"
    rubrics ||--o{ rubric_criteria : "rubric_id"
    subjects {
        string code UK
        string name
    }
    assessments {
        uuid subject_id FK
        string title
        string status
        string created_by
        boolean is_demo
        text instructions
        boolean questions_visible
        boolean student_uploads_open
        datetime uploads_close_at
        json shown_questions
        datetime uploads_interrupted_at
        boolean interrupted_by_hiding
        string academic_year
        string semester
        string term_key
    }
    assessment_members {
        uuid assessment_id FK
        uuid user_id FK
        string role
        boolean can_publish
        uuid added_by FK
    }
    documents {
        uuid assessment_id FK
        string kind
        string filename
        string sha256
        integer size_bytes
        string storage_path
        boolean approved
        integer version
        string index_status
    }
    questions {
        uuid assessment_id FK
        string qid
        text text
        boolean approved
    }
    subquestions {
        uuid question_id FK
        string key
        string full_id
        text text
        float max_marks
        boolean approved
    }
    model_answers {
        uuid subquestion_id FK
        text text
        boolean approved
        integer version
        uuid source_document_id FK
    }
    rubrics {
        uuid subquestion_id FK
        boolean approved
        uuid source_document_id FK
    }
    rubric_criteria {
        uuid rubric_id FK
        string code
        integer position
        text description
        float max_marks
        json expected_concepts
        boolean partial_credit
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `subjects` | – | – |
| `assessments` | `instructions`, `uploads_close_at`, `shown_questions`, `uploads_interrupted_at`, `academic_year`, `semester` | `subject_id` → `subjects` (restrict) |
| `assessment_members` | `added_by` | `assessment_id` → `assessments` (cascade), `user_id` → `users` (restrict), `added_by` → `users` (restrict) |
| `documents` | – | `assessment_id` → `assessments` (cascade) |
| `questions` | – | `assessment_id` → `assessments` (cascade) |
| `subquestions` | `max_marks` | `question_id` → `questions` (cascade) |
| `model_answers` | `source_document_id` | `subquestion_id` → `subquestions` (cascade), `source_document_id` → `documents` (set null) |
| `rubrics` | `source_document_id` | `subquestion_id` → `subquestions` (cascade), `source_document_id` → `documents` (set null) |
| `rubric_criteria` | – | `rubric_id` → `rubrics` (cascade) |

## Students of an assessment and their sheets

```mermaid
erDiagram
    assessments ||--o{ assessment_students : "assessment_id"
    students ||--o{ assessment_students : "student_id"
    users |o--o{ assessment_students : "added_by"
    students ||--o{ student_notices : "student_id"
    assessments ||--o{ student_notices : "assessment_id"
    assessments ||--o{ replacement_permissions : "assessment_id"
    students ||--o{ replacement_permissions : "student_id"
    submissions ||--o{ replacement_permissions : "submission_id"
    submissions |o--o| replacement_permissions : "new_submission_id"
    users |o--o{ replacement_permissions : "permitted_by"
    assessments ||--o{ submissions : "assessment_id"
    students ||--o{ submissions : "student_id"
    users |o--o{ submissions : "submitted_by_user_id"
    submissions ||--o{ student_responses : "submission_id"
    subquestions ||--o{ student_responses : "subquestion_id"
    assessment_students {
        uuid assessment_id FK
        uuid student_id FK
        uuid added_by FK
    }
    student_notices {
        uuid student_id FK
        uuid assessment_id FK
        string kind
        text reason
        json details
    }
    replacement_permissions {
        uuid assessment_id FK
        uuid student_id FK
        uuid submission_id FK
        uuid new_submission_id FK
        text reason
        boolean requested
        datetime closes_at
        datetime withdrawn_at
        datetime interrupted_at
        boolean interrupted_by_hiding
        uuid permitted_by FK
    }
    submissions {
        uuid assessment_id FK
        uuid student_id FK
        string filename
        string file_sha256
        string storage_path
        string status
        float ocr_confidence
        text error
        boolean ocr_review_confirmed
        uuid submitted_by_user_id FK
        json task
    }
    student_responses {
        uuid submission_id FK
        uuid subquestion_id FK
        text text
        boolean detected
        float ocr_confidence
        float mapping_confidence
        json region_ref
        boolean needs_review
        json review_reasons
        boolean extraction_edited
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `assessment_students` | `added_by` | `assessment_id` → `assessments` (cascade), `student_id` → `students` (restrict), `added_by` → `users` (restrict) |
| `student_notices` | `reason` | `student_id` → `students` (restrict), `assessment_id` → `assessments` (restrict) |
| `replacement_permissions` | `new_submission_id`, `withdrawn_at`, `interrupted_at`, `permitted_by` | `assessment_id` → `assessments` (restrict), `student_id` → `students` (restrict), `submission_id` → `submissions` (restrict), `new_submission_id` → `submissions` (restrict), `permitted_by` → `users` (no action) |
| `submissions` | `ocr_confidence`, `error`, `submitted_by_user_id`, `task` | `assessment_id` → `assessments` (cascade), `student_id` → `students` (cascade), `submitted_by_user_id` → `users` (no action) |
| `student_responses` | – | `submission_id` → `submissions` (cascade), `subquestion_id` → `subquestions` (restrict) |

## Evaluation, decision and result

```mermaid
erDiagram
    student_responses ||--o{ evaluation_plans : "response_id"
    evaluation_plans ||--o{ evaluation_tasks : "plan_id"
    evaluation_tasks ||--o{ evaluation_results : "task_id"
    student_responses ||--o{ evaluation_results : "response_id"
    evaluation_results ||--o{ evidence : "result_id"
    rubric_criteria ||--o{ evidence : "criterion_id"
    student_responses ||--o{ criterion_scores : "response_id"
    rubric_criteria ||--o{ criterion_scores : "criterion_id"
    evidence |o--o{ criterion_scores : "evidence_id"
    student_responses ||--o{ human_reviews : "response_id"
    users |o--o{ human_reviews : "reviewer_user_id"
    submissions ||--o| assessment_results : "submission_id"
    evaluation_plans {
        uuid response_id FK
        string response_type
        string status
        boolean superseded
    }
    evaluation_tasks {
        uuid plan_id FK
        string evaluator
        text reason
        json input_ref
        string status
        integer attempts
        text error
        datetime started_at
        datetime finished_at
    }
    evaluation_results {
        uuid task_id FK
        uuid response_id FK
        json raw_output
        string model
        string retrieval_status
        json retrieved_chunks
    }
    evidence {
        uuid result_id FK
        uuid criterion_id FK
        string status
        text evidence_text
        float confidence
        json source_refs
        json region_ref
    }
    criterion_scores {
        uuid response_id FK
        uuid criterion_id FK
        uuid evidence_id FK
        float awarded
        float max_marks
        float confidence
        json flags
    }
    human_reviews {
        uuid response_id FK
        string reviewer
        uuid reviewer_user_id FK
        string action
        float ai_marks
        float final_marks
        float max_marks
        text comment
    }
    assessment_results {
        uuid submission_id FK
        float ai_total
        float final_total
        float max_total
        string status
        float overall_confidence
        boolean review_required
        json flags
        boolean published
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `evaluation_plans` | – | `response_id` → `student_responses` (cascade) |
| `evaluation_tasks` | `error`, `started_at`, `finished_at` | `plan_id` → `evaluation_plans` (cascade) |
| `evaluation_results` | – | `task_id` → `evaluation_tasks` (cascade), `response_id` → `student_responses` (cascade) |
| `evidence` | – | `result_id` → `evaluation_results` (cascade), `criterion_id` → `rubric_criteria` (restrict) |
| `criterion_scores` | `evidence_id` | `response_id` → `student_responses` (cascade), `criterion_id` → `rubric_criteria` (restrict), `evidence_id` → `evidence` (set null) |
| `human_reviews` | `reviewer_user_id`, `ai_marks`, `max_marks` | `response_id` → `student_responses` (cascade), `reviewer_user_id` → `users` (no action) |
| `assessment_results` | `ai_total`, `final_total` | `submission_id` → `submissions` (cascade) |

## Outcome-based education

```mermaid
erDiagram
    users ||--o{ programmes : "owner_user_id"
    subjects ||--o{ course_plans : "subject_id"
    users ||--o{ course_plans : "owner_user_id"
    programmes |o--o{ course_plans : "programme_id, owner_user_id"
    course_plans ||--o{ course_outcomes : "plan_id"
    course_plans ||--o{ programme_outcomes : "plan_id"
    course_outcomes ||--o{ outcome_mappings : "course_outcome_id"
    programme_outcomes ||--o{ outcome_mappings : "programme_outcome_id"
    course_plans ||--o{ assessment_weights : "plan_id"
    assessments ||--o{ assessment_weights : "assessment_id"
    subquestions ||--o{ question_outcomes : "subquestion_id"
    course_plans ||--o{ question_outcomes : "plan_id"
    course_outcomes ||--o{ question_outcomes : "course_outcome_id, plan_id"
    programmes {
        uuid owner_user_id FK
        string institution
        string department
        string name
        string match_key
    }
    course_plans {
        uuid subject_id FK
        uuid owner_user_id FK
        float target_percent
        float level1_percent
        float level2_percent
        float level3_percent
        uuid programme_id FK
        string po_method
        float co_target_level
        float po_target_level
        string academic_year
        string semester
        string term_key
    }
    course_outcomes {
        uuid plan_id FK
        text description
        string code
        string code_key
    }
    programme_outcomes {
        uuid plan_id FK
        string kind
        text description
        string code
        string code_key
    }
    outcome_mappings {
        uuid course_outcome_id FK
        uuid programme_outcome_id FK
        integer strength
    }
    assessment_weights {
        uuid plan_id FK
        uuid assessment_id FK
        float weight
    }
    question_outcomes {
        uuid subquestion_id FK
        uuid plan_id FK
        uuid course_outcome_id FK
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `programmes` | – | `owner_user_id` → `users` (restrict) |
| `course_plans` | `target_percent`, `level1_percent`, `level2_percent`, `level3_percent`, `programme_id`, `po_method`, `co_target_level`, `po_target_level`, `academic_year`, `semester` | `subject_id` → `subjects` (restrict), `owner_user_id` → `users` (restrict), `programme_id, owner_user_id` → `programmes` (restrict) |
| `course_outcomes` | – | `plan_id` → `course_plans` (cascade) |
| `programme_outcomes` | – | `plan_id` → `course_plans` (cascade) |
| `outcome_mappings` | – | `course_outcome_id` → `course_outcomes` (cascade), `programme_outcome_id` → `programme_outcomes` (cascade) |
| `assessment_weights` | – | `plan_id` → `course_plans` (cascade), `assessment_id` → `assessments` (cascade) |
| `question_outcomes` | – | `subquestion_id` → `subquestions` (cascade), `plan_id` → `course_plans` (cascade), `course_outcome_id, plan_id` → `course_outcomes` (cascade) |

## Audit

```mermaid
erDiagram
    users |o--o{ audit_logs : "actor_user_id"
    audit_logs {
        string actor
        uuid actor_user_id FK
        string action
        string entity
        string entity_id
        json payload
    }
```

| Table | May be empty | References (when the other row is deleted) |
| --- | --- | --- |
| `audit_logs` | `actor_user_id` | `actor_user_id` → `users` (no action) |
