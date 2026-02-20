# PRD — Learning Feedback Loop Agent

## Project codename
Learning Insight Loop

## Document status
Draft v1

## Owner
Alessandro Kayed


---

# 1. Executive summary

Build a demo-grade but product-shaped web application that helps teachers upload a **PDF class assessment** containing **digitally typed questions** and **digitally handwritten student answers**, then runs a **multi-agent analysis workflow** to:

1. extract the assessment structure and student responses from the PDF
2. evaluate answers per student and per question
3. detect recurring misconceptions across the class
4. propose teacher actions and differentiated intervention strategies
5. generate a follow-up recovery activity

The app should feel like a plausible future add-on to an education AI product already strong in **quiz/verifiche generation**, **bureaucratic document support**, **didactic image generation**, and **community-shared templates** rather than a generic AI demo. Public Minerva pages emphasize personalized/interattive quizzes, educational document drafting such as UDA/PEI/PDP, AI-generated educational images, and a community area for shared interactive activities. citeturn609884search0turn609884search1turn609884search2turn609884search3

The product thesis is that the next high-value layer after content generation is **post-assessment decision support** for teachers: understanding what the class actually misunderstood and what to do next.

---

# 2. Product vision

## One-line vision
Turn raw student answers into actionable instructional decisions.

## Problem statement
Teachers can already generate activities, quizzes, and materials with AI, but after a class assessment they still spend time manually:

- reviewing responses
- spotting recurring errors
- inferring class-wide misconceptions
- deciding what to reteach
- creating follow-up recovery material

This project solves that post-assessment loop.

## Product promise
A teacher uploads a class assessment PDF and gets back, in minutes:

- structured extraction of questions and answers
- class-level understanding analysis
- misconception clusters
- student grouping suggestions
- next-step recommendations
- a ready-to-use recovery activity

---

# 3. Demo narrative

This should **not** be presented as “I built this for your company.”

Recommended positioning in the call:

> “It’s a demo idea I had discussed with a friend who teaches in high school. We were talking about how little support teachers have after a class assignment, when they need to turn many answers into concrete didactic decisions. I cleaned it up, put it on a VPS, and thought it could make for an interesting discussion.”

---

# 4. Goals and non-goals

## Goals

### Primary goals
- Demonstrate strong product thinking in the educational domain
- Demonstrate a clean multi-agent architecture using a shared state pattern
- Demonstrate document understanding on a realistic teacher input format: PDF
- Produce a polished UI with visible step-by-step agent execution
- Deliver one end-to-end happy path that works reliably in a live call

### Secondary goals
- Show alignment with a Django-based backend stack
- Show full-stack capability with React frontend
- Show practical LLM usage beyond simple chat or content generation

## Non-goals
- Full production-grade OCR pipeline
- Full authentication/authorization
- Real student data management
- Teacher collaboration features
- Long-term storage of classes and assessments
- Full analytics history across multiple classes
- Full i18n or accessibility compliance beyond reasonable defaults
- Enterprise-grade async queueing or observability

---

# 5. Success criteria

## Demo success criteria
A live demo is successful if the app can:

1. accept a sample PDF assessment
2. visibly process the file through multiple agents
3. produce a believable class-level diagnosis
4. propose didactic next steps that feel useful to a teacher
5. generate a differentiated recovery activity
6. look polished enough to feel like a future product feature, not a hackathon toy

## Qualitative success criteria
The viewer should think:

- “This is close to a real product extension.”
- “This person understands the teacher workflow.”
- “This person can structure AI systems, not just call an LLM.”

---

# 6. Target users

## Primary user
Teacher for lower secondary / middle school

### Characteristics
- creates quizzes and assessments
- works with mixed student ability levels
- needs help interpreting many open answers quickly
- values time savings and pedagogical usefulness

## Secondary user
School coordinator / pedagogical lead evaluating class-level patterns

## Demo persona
Middle-school math teacher reviewing a first assessment on fractions

---

# 7. Core use case

## User story
As a teacher,
I want to upload a class assessment PDF,
so that I can quickly understand what my students got wrong,
what misconceptions are recurring,
and what I should do next in class.

## Main workflow
1. Teacher uploads assessment PDF
2. System extracts questions and student answers
3. Teacher reviews detected structure and confirms it
4. System runs multi-agent analysis
5. Teacher sees:
   - question-level performance
   - misconception clusters
   - student groups
   - recommended next actions
   - generated recovery activity
6. Teacher can export the results

---

# 8. Input format

## Required input
A **PDF** assessment file containing:

- one class assessment
- 4–5 questions
- questions written in digital text
- 4–5 student answer sections
- answers written with legible digital handwriting / pen input

## Recommended assumptions for the demo
To maximize reliability:

- PDF layout should be clean and consistent
- questions should be clearly numbered
- each student section should be clearly separated
- handwriting should be readable
- no skewed scans, no low-resolution images, no chaotic margins

## Why PDF instead of CSV
PDF is the preferred input because it is closer to a real teacher workflow and showcases document understanding. CSV may exist internally as a transformed representation but should not be the primary user input.

---

# 9. Output definition

The final output must be organized into five product sections.

## 9.1 Assessment extraction preview
Shows the parsed structure before full analysis:

- assessment title
- subject
- class
- question list
- detected students
- detected answers

## 9.2 Question analysis
For each question:

- correct / partially correct / incorrect rate
- common error types
- confidence of extraction and evaluation
- short diagnostic note

## 9.3 Misconception map
Cluster recurring conceptual problems across the class:

- misconception label
- explanation in teacher-friendly language
- which students are affected
- evidence from answers
- severity estimate

## 9.4 Teacher action plan
Actionable next steps:

- what to reteach
- suggested instructional approach
- grouping suggestion
- immediate classroom intervention
- optional 10-minute recovery strategy

## 9.5 Generated recovery activity
A ready-to-use mini follow-up activity with:

- objective
- 3 differentiated difficulty levels or groups
- short teacher instructions
- 3–5 practice items
- expected misconception being targeted

---

# 10. Product scope

## In scope for v1
- Upload a single PDF assessment
- Parse and structure the assessment via vision-enabled extraction
- Confirm or edit parsed structure
- Run shared-state multi-agent analysis
- Show real-time or near-real-time agent progress in the UI
- Render final insight dashboard
- Export final output as markdown or PDF summary

## Out of scope for v1
- Bulk upload of many PDFs in one job
- Real handwritten OCR benchmarking
- Longitudinal student tracking across multiple assessments
- LMS integration
- Gradebook integration
- Multi-teacher collaboration
- Teacher feedback learning loop

---

# 11. Functional requirements

## FR-1 Upload assessment PDF
The system must allow the user to upload one PDF.

### Acceptance criteria
- Accept `.pdf`
- Reject other formats with a clear message
- File size limit can be moderate, e.g. 10 MB
- Show upload success and a document preview state

## FR-2 Extract document structure
The system must extract:

- metadata if present
- question list
- student identifiers or labels
- answer text per student per question

### Acceptance criteria
- Extraction result is transformed into structured JSON
- User can review extracted data before analysis
- User can manually correct extraction fields if needed

## FR-3 Run multi-agent analysis
The system must execute multiple specialized agents on shared state.

### Acceptance criteria
- Agent statuses are visible in the UI
- Each agent appends outputs to the shared state
- Final output is only shown after reviewer pass or graceful completion

## FR-4 Generate insight dashboard
The system must show:

- class summary
- question summary
- misconception map
- student grouping
- teacher action plan
- recovery activity

## FR-5 Export results
The system must let the user export the final report.

### Acceptance criteria
- Export as markdown
- Optional export as HTML or PDF

## FR-6 Demo mode reliability
The system must support a predictable demo mode.

### Acceptance criteria
- A fixed seeded sample PDF is available
- Optional fallback fixture JSON exists in case extraction fails
- Developer switch can use fixture extraction without exposing this to normal users

---

# 12. Non-functional requirements

## Performance
- Demo path should complete in roughly 10–30 seconds depending on LLM latency
- UI must continuously show progress so the user never sees a dead screen

## Reliability
- No silent failure states
- If extraction is low-confidence, the user is prompted to review/confirm
- If one analysis step fails, show best-effort partial output instead of crashing

## Security
- Store only sample/demo data
- No real student personal data required
- No persistent retention beyond session unless explicitly saved

## Maintainability
- Clear module separation between ingestion, orchestration, analysis, and UI
- Strong typing where practical
- JSON schemas or Pydantic models for state validation

## Explainability
- Final insight cards should be teacher-friendly
- Internal agent debug traces may exist but should be hidden behind a dev toggle

---

# 13. Information architecture

## Main screens
1. Upload / workspace screen
2. Extraction review modal or panel
3. Analysis run screen with Mission Control visualization
4. Results dashboard
5. Export screen or inline export action

## Navigation model
Single-page app with progressive steps:

- Step 1: Upload
- Step 2: Review extraction
- Step 3: Analyze
- Step 4: Results

---

# 14. UI direction — Mission Control

## UI concept
A polished operator-style interface where the teacher’s document enters a visible reasoning pipeline. The emphasis is on **workflow clarity**, not theatrical AI personalities.

## Layout

### Left panel — Teacher input
- upload area
- subject dropdown/input
- class input
- learning objective input
- analyze button
- sample PDF shortcut button

### Center panel — Agent pipeline
Horizontal or vertical connected nodes:

1. Document Ingestion
2. Assessment Parser
3. Answer Evaluator
4. Misconception Detector
5. Intervention Planner
6. Recovery Generator
7. Reviewer

Each node shows:
- status: pending / running / done / warning
- a 1-line description
- mini output snippet when complete

Animation behavior:
- active node glows
- connection line animates toward the next node
- completed nodes collapse to summary view
- progress updates stream in during execution

### Right panel — Shared state / insight preview
Tabbed or stacked cards:
- extraction preview
- question stats
- misconception clusters
- recommendations
- follow-up activity

## Visual style
- clean, premium, minimal
- dark or neutral theme acceptable
- subtle gradients okay
- smooth motion, not flashy
- product-grade typography
- no hacker aesthetics

## Recommended frontend tools
- React
- Tailwind CSS
- Framer Motion
- Recharts for simple charts if needed

---

# 15. UX flow

## Step 1 — Upload
Teacher uploads PDF or clicks “Use sample assessment”.

## Step 2 — Extraction review
System shows:
- detected questions
- detected students
- answer matrix
User can confirm or correct before analysis.

## Step 3 — Analyze
Teacher clicks “Run feedback loop”.

Mission Control pipeline begins:
- nodes activate one by one
- snippets appear
- final results populate progressively

## Step 4 — Results
Teacher sees dashboard sections:
- class snapshot
- question analysis
- misconception map
- student clusters
- teacher action plan
- recovery activity

## Step 5 — Export
Teacher exports markdown summary or copies text.

---

# 16. Multi-agent system design

## Architectural pattern
Primary pattern: **Blackboard / Shared State**

Supporting pattern: **Final reviewer / critic pass**

## Why this pattern
- easy to explain
- modular and extensible
- each agent has clear responsibility
- ideal for visible step-by-step execution
- avoids overcomplicating the stack with external orchestration frameworks

## Shared state principles
- each agent reads from the same central state object
- each agent writes only its own output sections
- shared state is versioned per run
- state is validated after each agent step

---

# 17. Agent roster

## Agent 1 — DocumentIngestionAgent
### Responsibility
Read uploaded PDF and extract structured assessment content using vision-enabled LLM input.

### Inputs
- raw PDF file
- optional subject/class metadata

### Outputs written to state
- `document_pages`
- `raw_extraction`
- `extraction_confidence`
- `needs_review`

## Agent 2 — AssessmentParserAgent
### Responsibility
Normalize raw extraction into canonical schema.

### Outputs
- `assessment`
- `questions`
- `students`
- `answer_matrix`

## Agent 3 — AnswerEvaluationAgent
### Responsibility
Evaluate each answer against the question and learning objective.

### Outputs
- `answer_evaluations`
- `question_summaries`
- `student_understanding_scores`

## Agent 4 — MisconceptionDetectorAgent
### Responsibility
Find recurring error patterns and conceptual misunderstandings.

### Outputs
- `misconception_clusters`
- `evidence_map`
- `severity_estimates`

## Agent 5 — InterventionPlannerAgent
### Responsibility
Translate diagnosis into concrete teacher actions.

### Outputs
- `teacher_action_plan`
- `student_groups`
- `suggested_reteaching_strategy`

## Agent 6 — RecoveryGeneratorAgent
### Responsibility
Generate a short differentiated follow-up activity.

### Outputs
- `recovery_activity`

## Agent 7 — ReviewerAgent
### Responsibility
Check coherence, avoid contradictions, tighten wording.

### Outputs
- `review_notes`
- `final_report`
- optional corrected versions of earlier sections

---

# 18. Shared state schema

```json
{
  "run_id": "uuid",
  "status": "pending|running|completed|failed|partial",
  "input": {
    "subject": "Matematica",
    "class_name": "1A",
    "learning_objective": "Comprendere le frazioni equivalenti",
    "pdf_filename": "verifica_frazioni_1A.pdf"
  },
  "document": {
    "page_count": 0,
    "document_pages": [],
    "raw_extraction": null,
    "extraction_confidence": null,
    "needs_review": false
  },
  "assessment": {
    "title": "",
    "questions": [],
    "students": [],
    "answer_matrix": []
  },
  "analysis": {
    "answer_evaluations": [],
    "question_summaries": [],
    "student_understanding_scores": [],
    "misconception_clusters": [],
    "evidence_map": [],
    "severity_estimates": [],
    "student_groups": [],
    "teacher_action_plan": [],
    "suggested_reteaching_strategy": null,
    "recovery_activity": null
  },
  "review": {
    "review_notes": [],
    "final_report": null
  },
  "trace": [
    {
      "agent": "DocumentIngestionAgent",
      "status": "completed",
      "started_at": "",
      "ended_at": "",
      "summary": ""
    }
  ],
  "errors": []
}
```

---

# 19. Internal domain models

## Assessment
- id
- title
- subject
- class_name
- learning_objective
- questions[]
- students[]

## Question
- id
- index
- text
- expected_skill

## Student
- id
- display_name

## StudentAnswer
- student_id
- question_id
- answer_text
- extraction_confidence

## AnswerEvaluation
- student_id
- question_id
- correctness: correct | partial | incorrect
- short_feedback
- likely_error_type
- confidence

## MisconceptionCluster
- id
- label
- description
- affected_students[]
- related_questions[]
- evidence_quotes[]
- severity

## TeacherRecommendation
- title
- rationale
- suggested_format
- target_students[]
- duration_minutes

---

# 20. API design

## Stack
- Django
- Django Ninja
- SQLite

## Proposed endpoints

### `POST /api/runs`
Create a new analysis run.

Request:
- subject
- class_name
- learning_objective
- pdf file

Response:
- run_id
- initial status

### `GET /api/runs/{run_id}`
Get current state summary and progress.

Response:
- overall status
- current agent
- progress
- trace
- partial output sections

### `POST /api/runs/{run_id}/review-extraction`
Confirm or edit extracted structure.

Request:
- corrected questions
- corrected students
- corrected answer matrix

### `POST /api/runs/{run_id}/analyze`
Start or continue full analysis pipeline.

### `GET /api/runs/{run_id}/results`
Fetch final report and output sections.

### `GET /api/runs/{run_id}/export.md`
Return markdown report.

## Optional dev/demo endpoints
### `POST /api/dev/sample-run`
Launch run from bundled sample PDF.

### `POST /api/dev/sample-run-fixture`
Launch run from fixture JSON instead of live extraction.

---

# 21. Frontend application structure

## Suggested React pages/components

### Pages
- `UploadPage`
- `ReviewExtractionPage`
- `MissionControlPage`
- `ResultsPage`

### Core components
- `PdfUploadCard`
- `AssessmentPreview`
- `AgentPipeline`
- `AgentNodeCard`
- `SharedStatePreview`
- `QuestionAnalysisTable`
- `MisconceptionClusterCard`
- `StudentGroupCard`
- `TeacherActionPlanCard`
- `RecoveryActivityCard`
- `ExportPanel`

### Motion components
- `AnimatedConnector`
- `RunStatusBadge`
- `StreamingSummaryText`

---

# 22. Backend application structure

## Suggested Django apps
- `core` — project settings, shared utilities
- `runs` — run creation/status/state persistence
- `ingestion` — PDF handling and extraction
- `agents` — agent classes and orchestration
- `reports` — export and final report formatting
- `api` — Ninja routers and schemas

## Suggested folders

```text
backend/
  manage.py
  project/
  apps/
    api/
    runs/
    ingestion/
    agents/
    reports/
  media/
  db.sqlite3
frontend/
  src/
    pages/
    components/
    hooks/
    lib/
```

---

# 23. PDF ingestion strategy

## Approach
Use a vision-capable LLM call to extract a structured representation from the uploaded PDF, then validate and normalize it.

This is a demo-friendly approach because vision models can work well on mixed printed text and handwritten content in a controlled PDF layout. OpenAI’s file input guidance explicitly supports PDF inputs in ways that combine extracted text and page images, which suits mixed text-and-handwriting documents. citeturn609884search4turn396286view0

## Extraction pipeline
1. receive PDF
2. convert/store file
3. send PDF to vision-capable LLM for structured extraction
4. parse model output into canonical JSON
5. validate against schema
6. ask for user review if confidence is low or fields are missing

## Prompting requirements for extraction
The model should return structured JSON containing:
- title
- subject if inferable
- numbered questions
- list of students
- answer text per student per question
- confidence notes
- ambiguity flags

## Reliability guardrails
- use strict JSON schema or Pydantic model
- validate presence of all questions and all student answer sets
- if fields are missing, flag `needs_review = true`
- keep a hidden fixture fallback for demo reliability

---

# 24. Orchestration design

## Orchestrator behavior
- create run state
- execute agents sequentially
- persist state after each agent
- append trace entry after each step
- emit UI progress updates
- continue on recoverable issues
- fail gracefully on unrecoverable issues

## Execution strategy
Simple synchronous orchestration is acceptable for v1.

Recommended behavior:
- request begins analysis
- backend executes full pipeline
- frontend polls every 1–2 seconds for run status
- status updates animate the Mission Control nodes

No Celery is required for v1.

---

# 25. Prompt design guidelines

## General rules
- prefer structured JSON output whenever possible
- keep each agent narrowly scoped
- separate extraction, evaluation, diagnosis, and generation
- avoid asking one agent to do everything

## Agent prompting philosophy

### Evaluation agent prompt style
Should classify each answer with:
- correctness
- short rationale
- likely misunderstanding
- confidence

### Misconception agent prompt style
Should aggregate across evaluations and ask:
- what conceptual errors recur?
- which students show each pattern?
- what evidence supports the claim?

### Intervention agent prompt style
Should think like a teacher coach, not a general tutor:
- what should the teacher do next lesson?
- what format suits the misconception?
- what is feasible in 10–15 minutes?

### Recovery generator prompt style
Should produce:
- concise, printable, actionable material
- differentiated support
- explicit tie to the misconception clusters

---

# 26. Demo dataset specification

## Primary demo scenario
### Subject
Mathematics

### Class
1A, middle school / first year lower secondary

### Learning objective
Understand fractions and equivalent fractions

### Number of students
5

### Number of questions
5

## Questions
1. Che cos’è una frazione?
2. 1/2 e 2/4 sono equivalenti? Spiega perché.
3. Quale frazione è maggiore tra 3/4 e 2/3? Spiega.
4. Rappresenta 2/5 come parte di un intero.
5. In una pizza divisa in 8 fette, se ne mangi 4, che frazione hai mangiato? È uguale a 1/2?

## Desired answer distribution
- some correct answers
- some partially correct answers
- recurring misconception around comparing fractions by absolute numbers
- recurring misconception around numerator/denominator meaning
- at least one student with broadly solid understanding
- at least one student with broader confusion

## Expected class diagnosis
The system should identify at least these patterns:
- students confusing numerator/denominator absolute size with fraction value
- weak conceptual understanding of equivalence
- some students relying on visual intuition without explicit reasoning

## Expected teacher recommendations
- reteach equivalent fractions visually
- use area model or pizza model
- create a guided comparison exercise for fraction magnitude
- split students into at least two support groups

## Expected recovery activity
A short differentiated activity targeting equivalent fractions and comparison.

---

# 27. Example user-facing output tone

The final output should sound like a practical assistant for teachers.

Example tone:
- clear
- warm
- concrete
- not overly academic
- not generic corporate language

Example phrasing:
- “Several students appear to compare fractions by looking at larger numbers rather than the relationship between numerator and denominator.”
- “A short visual reteaching segment using area models may help consolidate the idea of equivalence.”

---

# 28. Export format

## Markdown export sections
- title
- input summary
- class snapshot
- question-by-question analysis
- misconception map
- student groups
- teacher action plan
- recovery activity
- agent trace summary

## Optional PDF export
Not mandatory for v1. Markdown is sufficient.

---

# 29. Error handling

## Cases to handle
- invalid file
- unreadable extraction
- missing questions
- incomplete student answers
- LLM timeout
- malformed JSON from model

## UX behavior
- show a clear message
- preserve partial results if possible
- allow retry of extraction or analysis
- allow manual correction before retry

---

# 30. Logging and traceability

## What to log
- run creation
- file upload metadata
- per-agent start/end
- extraction confidence
- output validation failures
- final run status

## What to show in UI
- minimal readable trace
- no raw tokens or noisy debug logs by default

## Dev mode
- optional expanded agent trace
- raw JSON preview

---

# 31. Technical implementation notes for Codex

## Suggested backend choices
- Python 3.11+
- Django 5+
- Django Ninja
- Pydantic for schemas
- SQLite
- OpenAI SDK

## Suggested frontend choices
- React + Vite
- Tailwind CSS
- Framer Motion
- React Query or lightweight fetch hooks

## Communication pattern
- polling from frontend every 1–2 seconds is sufficient
- websockets are optional, not required

## Persistence
Store runs and state snapshots in SQLite for simplicity.

## File handling
Store uploaded PDFs in a local media folder.

---

# 32. Delivery plan

## Phase 1 — foundation
- initialize Django backend
- initialize React frontend
- build run model/state persistence
- implement upload endpoint

## Phase 2 — ingestion
- implement PDF ingestion flow
- implement structured extraction via OpenAI
- validate and normalize extraction
- build extraction review UI

## Phase 3 — agent pipeline
- implement shared state orchestrator
- implement all agent classes
- store trace events
- expose polling endpoint

## Phase 4 — Mission Control UI
- build pipeline visualization
- connect status polling
- animate active node transitions

## Phase 5 — results dashboard
- build question analysis cards/tables
- build misconception map cards
- build action plan and recovery activity cards
- add export

## Phase 6 — demo hardening
- add sample PDF
- add fixture fallback
- tune prompts
- test full happy path repeatedly

---

# 33. Acceptance test plan

## End-to-end test case
### Given
A bundled sample PDF with 5 questions and 5 students

### When
The user uploads the PDF, confirms extraction, and runs analysis

### Then
The system should:
- display all 7 agents in the Mission Control pipeline
- mark each agent as completed in order
- produce question-level summaries
- identify at least 2 misconception clusters
- produce at least 2 student groups
- generate 1 recovery activity
- allow markdown export

## UI acceptance checks
- upload feels smooth
- pipeline animation is understandable
- results are legible in under 30 seconds
- no jarring layout shifts

## Reliability acceptance checks
- fixture mode can complete the demo without live extraction dependency
- malformed extraction can be manually corrected

---

# 34. Stretch goals

Optional, only if time remains.

## Stretch goal A
Second demo dataset for Italian reading comprehension

## Stretch goal B
“Compare before/after intervention” mock mode

## Stretch goal C
Teacher settings affecting intervention style:
- concise
- inclusive
- visual-first

## Stretch goal D
Confidence visualization per question or misconception cluster

---

# 35. Key design principles

1. Product-first, not AI-first
2. Teacher value over technical spectacle
3. Visible reasoning without overwhelming the user
4. Realistic document input over artificial structured input
5. Strong demo reliability over unnecessary scope
6. A future add-on to an education platform, not a toy app

---

# 36. Final positioning statement

This project is a **post-assessment instructional decision engine**.

It is intentionally designed to complement products that already help teachers generate quizzes, documents, and educational content by adding the next layer: helping them understand class performance and decide what to do next. Public Minerva materials highlight quiz generation, educational writing support, image generation, and community-shared resources, which makes this kind of post-assessment insight layer a plausible strategic extension rather than a duplicate feature. citeturn609884search0turn609884search1turn609884search2turn609884search3

