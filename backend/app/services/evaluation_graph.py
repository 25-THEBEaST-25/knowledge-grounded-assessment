"""The evaluation of one answer as a LangGraph workflow: which step comes next, and the state that passes between steps.
The steps themselves are the functions of orchestrator.py; docs/ai-workflow.md has the diagram.

What the graph guarantees by its shape, and test_evaluation_graph.py checks:
- marks are calculated only after the readings were validated and, if there are two, compared;
- every way that reaches the marks passes `store_proposal`, which first checks that nothing changed meanwhile;
- no step publishes, reviews or decides anything: the workflow ends by handing the answer to a person.

One run is one database transaction, which the caller commits. The state lives in memory only and is never checkpointed: it
holds a student's words, and a half-finished run has nothing worth keeping. What must survive a restart is in the database:
answers already evaluated are skipped when the sheet is evaluated again, so an interrupted run goes on where it stopped. A
person's decision is not a pause of this graph either. It can come weeks later, from anybody with the right, and is
checked against the database then (review_service.record_review)."""
import operator
from typing import Annotated, Callable, Dict, List, Literal, Mapping, Optional

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field

from backend.app.services.assessment_engine import EvidenceItem
from backend.app.services.policy import ConfidenceAssessment
from backend.app.services.text_evaluator import EvaluatorOutput

VERSION = 2  # stored with every run; raise it when steps or their order change
_MAX_STEPS = 25  # there is no cycle, so this is never reached; it stops one that is added by mistake

Outcome = Literal["ALREADY_EVALUATED", "BLOCKED", "DONE", "FAILED"]


class _Strict(BaseModel):
    # hide_input_in_errors: an error reaches the log, and the values here are students' words
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, arbitrary_types_allowed=True)


class Reading(_Strict):
    number: int = Field(ge=1, le=2)
    output: EvaluatorOutput
    diagnostics: Dict


class ReadingFailure(_Strict):
    error: str = Field(max_length=500)
    provider_unavailable: bool = False


class EvaluationState(_Strict):
    """Checked before every step: a step that returns something of another kind stops the run, and nothing is stored."""
    force: bool = False
    outcome: Optional[Outcome] = None
    plan_id: Optional[str] = None
    # What was read when the run began. Compared again before anything is stored.
    answer_text: str = ""
    judged_against: Dict[str, str] = Field(default_factory=dict)
    # Reasons for a person to look closely, from any step.
    flags: Annotated[List[str], operator.add] = Field(default_factory=list)
    blocked: bool = False  # nothing to mark, or nothing to mark it against
    has_evaluator: bool = True
    by_rules: bool = False  # the evaluator is a fixed comparison (choice_evaluator): no AI is asked
    read_twice: bool = False
    # What the AI said. Never marks.
    readings: Annotated[List[Reading], operator.add] = Field(default_factory=list)
    failure: Optional[ReadingFailure] = None
    evidence_by_reading: List[List[EvidenceItem]] = Field(default_factory=list)
    differing: List[str] = Field(default_factory=list)
    evidence: List[EvidenceItem] = Field(default_factory=list)
    # What the rules made of it.
    ai_total: Optional[float] = None
    max_total: float = 0.0
    confidence: Optional[ConfidenceAssessment] = None
    # Every step taken, in order.
    path: Annotated[List[str], operator.add] = Field(default_factory=list)


# ---------- which step comes next ----------
def after_load(s: EvaluationState) -> str:
    return "stop" if s.outcome else "go on"


def after_plan(s: EvaluationState) -> str:
    return "nothing to mark" if s.blocked else "no evaluator" if not s.has_evaluator else "fixed rules" if s.by_rules else "read"


def after_first_reading(s: EvaluationState) -> str:
    return "failed" if s.failure else "read again" if s.read_twice else "read once"


def after_second_reading(s: EvaluationState) -> str:
    return "failed" if s.failure else "read twice"


def after_confidence(s: EvaluationState) -> str:
    sure = s.confidence is not None and s.confidence.band == "HIGH_CANDIDATE" and not s.confidence.mandatory_review
    return "candidate" if sure else "look closely"


STEPS = ("load_answer", "check_material", "plan_evaluation", "compare_option", "retrieve_context", "first_reading",
         "second_reading", "validate_reading", "validate_readings", "compare_readings", "store_proposal", "assess_confidence", "flag_for_person",
         "offer_as_candidate", "record_outcome")


def _named(name: str, step: Callable) -> Callable:
    def run(state: EvaluationState, runtime) -> Dict:
        return {**(step(state, runtime.context) or {}), "path": [name]}
    return run


def build(steps: Mapping[str, Callable], context_schema: type):
    """`steps`: one function (state, context) -> changed fields for each name in STEPS."""
    if set(steps) != set(STEPS):
        raise ValueError(f"steps missing or unknown: {sorted(set(steps) ^ set(STEPS))}")
    g = StateGraph(EvaluationState, context_schema=context_schema)
    for name in STEPS:
        g.add_node(name, _named(name, steps[name]))
    g.add_edge(START, "load_answer")
    g.add_conditional_edges("load_answer", after_load, {"stop": END, "go on": "check_material"})
    g.add_edge("check_material", "plan_evaluation")
    g.add_conditional_edges("plan_evaluation", after_plan, {
        "nothing to mark": "store_proposal", "no evaluator": "store_proposal", "fixed rules": "compare_option", "read": "retrieve_context"})
    g.add_edge("compare_option", "store_proposal")
    g.add_edge("retrieve_context", "first_reading")
    g.add_conditional_edges("first_reading", after_first_reading, {
        "failed": "store_proposal", "read again": "second_reading", "read once": "validate_reading"})
    g.add_conditional_edges("second_reading", after_second_reading, {
        "failed": "store_proposal", "read twice": "validate_readings"})
    g.add_edge("validate_reading", "store_proposal")  # the only one; two readings have a step of their own, because
    g.add_edge("validate_readings", "compare_readings")  # from there no way leads past the comparison
    g.add_edge("compare_readings", "store_proposal")
    g.add_edge("store_proposal", "assess_confidence")
    g.add_conditional_edges("assess_confidence", after_confidence, {
        "look closely": "flag_for_person", "candidate": "offer_as_candidate"})
    g.add_edge("flag_for_person", "record_outcome")
    g.add_edge("offer_as_candidate", "record_outcome")
    g.add_edge("record_outcome", END)
    return g.compile(name="answer_evaluation")


def recorded_steps(input_refs) -> Optional[Dict]:
    """The steps one run took, from its tasks' `input_ref`. None for a run from before the workflow recorded them."""
    return next((ref["workflow"] for ref in input_refs if ref and ref.get("workflow")), None)


def run(graph, context, *, force: bool) -> EvaluationState:
    # LangGraph would send every step's state, with the student's answer in it, to LangSmith if the environment has
    # LANGSMITH_TRACING set, for whatever reason. Never here.
    with tracing_context(enabled=False):
        return EvaluationState.model_validate(
            graph.invoke(EvaluationState(force=force), context=context, config={"recursion_limit": _MAX_STEPS}))
