# SNAPTIX

SNAPTIX helps faculty mark handwritten answer sheets. The AI proposes marks, a person decides them, and students see only what has been published.

## Language

### People

**Owner**:
A faculty member responsible for an **Assessment**: its materials, **Roster**, team and results.
_Avoid_: Creator, admin

**Grader**:
A faculty member added to an **Assessment** to mark it, who may publish results only if the **Owner** allows it.
_Avoid_: Evaluator, reviewer

**Roster**:
The students assigned an **Assessment** by its **Owner**.
_Avoid_: Class list, enrolment

### Assessment

**Assessment**:
One test, with its questions, model answers, rubrics and instructions. Every question in it counts towards the total.
_Avoid_: Exam, assignment

**Approval**:
The **Owner**'s statement that an **Assessment**'s questions and marking material are ready to use. A change to them ends it.
_Avoid_: Confirmation, sign-off

**Instructions correction**:
A change to the instructions after a student has answered under them, made with a reason that students read.
_Avoid_: Edit, update

**Choice question**:
A question whose answer is one option from a fixed list (a, b, c…). Fixed rules compare the chosen option with the one named in the model answer: no AI and no **Reading**. A person still decides the **Final marks**, as for every other answer. Not a **Choice paper**.
_Avoid_: MCQ, multiple choice, objective question

**Choice paper**:
A paper that tells students to answer only some of its questions ("answer any two"). **Not supported**: every question in an **Assessment** counts towards the total, so such a paper would be totalled wrongly. Distinct from a **Choice question**, which is supported.
_Avoid_: Optional questions, answer-any-two, question groups

### Answer sheets

**Answer sheet**:
One uploaded set of a student's answers to an **Assessment**.
_Avoid_: Submission, script, paper

**Current sheet**:
The one **Answer sheet** of a student that counts. Earlier ones are kept but never published.
_Avoid_: Latest upload, active submission

**Replacement permission**:
The **Owner**'s permission for one student to send one new **Answer sheet** until a closing time.
_Avoid_: Resubmission, reopening

**Upload pause**:
A time when students cannot upload because faculty changed or hid something, given back to them afterwards.
_Avoid_: Closed uploads, freeze

### Marks and results

**AI proposal**:
The marks the AI suggests for an answer it has judged. It never counts until a person accepts it. Where space is short, pages
and documents may say "AI marks".
_Avoid_: AI score

**Final marks**:
The marks a person decided for an answer.
_Avoid_: Score, grade

**Result**:
A student's **Final marks** and total for their **Current sheet**.
_Avoid_: Grade, report

**Published result**:
A **Result** the student can see. It cannot change while it is published.
_Avoid_: Released marks

**Unpublishing**:
The **Owner**'s withdrawal of a **Published result** so that it can be corrected. The student is told.
_Avoid_: Retracting, hiding

### Outcomes

**Course plan**:
One faculty member's outcomes, mappings and attainment rule for one subject in one **Term**. It covers the **Assessments** in that subject and term which they own.
_Avoid_: Syllabus, OBE setup

**Course outcome (CO)**:
Something students should be able to do after the course. A question assesses at most one.
_Avoid_: Objective, learning goal

**Programme outcome (PO)**:
Something graduates of the whole degree should be able to do. A **Course outcome** may support several.
_Avoid_: Graduate attribute

**Programme-specific outcome (PSO)**:
A **Programme outcome** that belongs to one branch of study.
_Avoid_: Department outcome

**Attainment rule**:
The target mark and the cut-offs for levels 1, 2 and 3 that faculty enter in a **Course plan**.
_Avoid_: Default thresholds, benchmark

**Assessment weight**:
How much one **Assessment** counts in the **CO attainment** of a **Course plan** beside the others, if faculty enter it.
_Avoid_: Importance, credit

**Target level**:
The attainment, up to 3, that faculty want outcomes to reach. Not the target mark of the **Attainment rule**, which is a student's.
_Avoid_: Target, goal, benchmark

**Weak outcome**:
An outcome whose attainment is below its **Target level**. Without a target level there are none.
_Avoid_: Failed outcome

**CO attainment**:
The level a **Course outcome** reached: the share of students who met the target mark, compared with the cut-offs. With **Assessment weights**, the weighted mean of its levels in each **Assessment**.
_Avoid_: CO score, average

**PO attainment**:
The figure from 0 to 3 of a **Programme outcome**, calculated from the levels of its **Course outcomes** and their strengths by the method faculty choose.
_Avoid_: PO score, PO level

**Programme**:
A degree programme as one faculty member entered it, to see their own **Course plans** of it together.
_Avoid_: Department, branch, course

**Term**:
The academic year and semester of an **Assessment** or **Course plan**, as faculty write them.
_Avoid_: Session, period

### AI evaluation

**Reading**:
One separate judgement of an answer against its rubric by the AI.
_Avoid_: Pass, run, vote

**Consensus judge**:
The fixed rules that compare two **Readings**. If they differ there is no **AI proposal**, and a person decides.
_Avoid_: AI judge, tie-breaker
