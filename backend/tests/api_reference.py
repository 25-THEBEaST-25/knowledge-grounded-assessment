"""Writes docs/api.md from the application itself: its routes and request fields (OpenAPI) and who may call them (the
policies that test_route_policies.py checks by calling every route). From the repository root:

    python -m backend.tests.api_reference

test_api_reference.py fails when the file is out of date."""
from pathlib import Path

from backend.app.main import app
from backend.tests.test_route_policies import POLICIES

FILE = Path(__file__).resolve().parents[2] / "docs" / "api.md"
WHO = {
    "public": "anyone", "session": "signed in", "staff session": "admin, faculty", "admin session": "admin",
    "student": "student, own data only", "faculty": "faculty, own work only", "assessment": "member of the assessment",
}
GROUPS = [("Service", ("/health", "/openapi", "/docs", "/redoc")), ("Accounts", ("/auth",)), ("Students", ("/students",)),
          ("Course plans and analytics", ("/course-plans", "/faculty", "/programmes", "/analytics")),
          ("Assessments", ("/assessments",)), ("Answer sheets", ("/submissions",)), ("Answers", ("/responses",)),
          ("Standalone tools", ("/evaluation", "/handwritten", "/materials"))]
HEAD = """# API reference

Generated from the application by `python -m backend.tests.api_reference`; do not edit it by hand. A test fails when it is out
of date.

- Sign in with `POST /auth/login`. The session is an HttpOnly cookie; every request that changes something also needs the
  `X-CSRF-Token` header with the token that signing in returns. Details: [security.md](security.md).
- "Who" is the kind of account that gets past the door. What a member may then do (view, grade, publish, manage) is checked in
  `backend/app/api/access.py`: the table is in [assessment-workflow.md](assessment-workflow.md).
- Whatever a caller may not know about answers `404`, as if it did not exist. `403`: this kind of account never may. `409`: the
  state changed or does not allow it now. `422`: the request itself is wrong. Errors say in `detail` what happened.
- Fields marked `*` are required.
"""


def _fields(operation: dict, schemas: dict) -> str:
    names = [p["name"] + ("*" if p.get("required") else "") for p in operation.get("parameters", []) if p["in"] == "query"]
    for body in operation.get("requestBody", {}).get("content", {}).values():
        ref = body["schema"].get("$ref") or next((x["$ref"] for x in body["schema"].get("allOf", []) if "$ref" in x), "")
        schema = schemas.get(ref.rsplit("/", 1)[-1], {})
        names += [f + ("*" if f in schema.get("required", []) else "") for f in schema.get("properties", {})]
    return ", ".join(f"`{n}`" for n in names) or "–"


def render() -> str:
    api = app.openapi()
    rows = {}
    for (method, path), policy in POLICIES.items():
        operation = api["paths"].get(path, {}).get(method.lower(), {})
        first = next((i for i, (_, prefixes) in enumerate(GROUPS) if path.startswith(prefixes)), 0)
        rows.setdefault(first, []).append((path, method, WHO[policy], _fields(operation, api["components"]["schemas"])))
    out = [HEAD]
    for i, (title, _) in enumerate(GROUPS):
        out.append(f"\n## {title}\n\n| Request | Who | Fields |\n| --- | --- | --- |\n")
        out += [f"| `{method} {path}` | {who} | {fields} |\n" for path, method, who, fields in sorted(rows.get(i, []))]
    return "".join(out)


if __name__ == "__main__":
    FILE.write_text(render())
    print(f"wrote {FILE}")
