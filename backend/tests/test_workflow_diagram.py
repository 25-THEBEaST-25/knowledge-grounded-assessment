"""docs/ai-workflow.md draws the evaluation graph. The drawing, its table of steps and the graph that runs are compared, so that none of
them can change alone."""
import re
from pathlib import Path

from langgraph.graph import END, START

from backend.app.services import evaluation_graph as g

TEXT = (Path(__file__).resolve().parents[2] / "docs" / "ai-workflow.md").read_text(encoding="utf-8")
DRAWN = {"S": START, "E": END}


def drawn_edges() -> set:
    """Each arrow of the first Mermaid drawing as (from, to), with the names of the steps in its boxes."""
    drawing = re.search(r"```mermaid\n(.*?)```", TEXT, re.S).group(1)
    names = {**dict(re.findall(r"(\w+)\[(\w+)\]", drawing)), **DRAWN}
    edges = set()
    for line in drawing.splitlines()[1:]:
        nodes = [names[re.match(r"\w+", part.strip()).group(0)] for part in re.split(r"--(?: [^>]*? --)?>", line) if part.strip()]
        edges |= set(zip(nodes, nodes[1:]))
    return edges


def test_the_drawing_is_the_graph_that_runs():
    graph = g.build({name: lambda state, context: {} for name in g.STEPS}, dict)
    assert drawn_edges() == {(e.source, e.target) for e in graph.get_graph().edges}


def test_every_step_and_every_field_of_the_state_is_explained():
    first_cells = " ".join(re.findall(r"^\| ([^|]*) \|", TEXT, re.M))
    explained = set(re.findall(r"`(\w+)", first_cells.replace("validate_reading(s)", "validate_reading`, `validate_readings")))
    assert set(g.STEPS) <= explained
    assert set(g.EvaluationState.model_fields) <= explained
