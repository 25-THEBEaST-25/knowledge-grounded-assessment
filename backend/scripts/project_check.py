"""Looks at SNAPTIX and says what needs a person: one line for each check. It only reads.

    python -m backend.scripts.project_check                   everything
    python -m backend.scripts.project_check health backup     only these parts
    python -m backend.scripts.project_check --json            for another program, such as Hermes (docs/HERMES_AUTOMATION.md)

health    do the API, its database and storage, and the pages answer?         backup   is the newest backup recent and complete?
security  known vulnerabilities, secrets, insecure calls                      docs     does every link in the documents lead somewhere?
ci        did every check pass on exactly this commit?                        release  is this commit reviewed, pushed and protected?

It never changes, sends, repairs, merges or deletes anything, never reads .env, and prints no key, name or mark. What it cannot look at is
SKIP, never OK. Exit code: 0 nothing failed, 1 something failed, 2 wrong use. Python's own library is enough."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OK, WARN, FAIL, SKIP = "OK", "WARN", "FAIL", "SKIP"
MAX_BACKUP_DAYS = 7


def _run(*command: str, cwd: Path = ROOT, seconds: int = 180) -> tuple:
    """(exit code, output), or (None, reason) if the program is not there or does not end."""
    program = shutil.which(command[0])
    if program is None:
        return None, f"{command[0]} is not installed"
    try:
        done = subprocess.run([program, *command[1:]], cwd=cwd, capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return None, f"{command[0]} did not end within {seconds} s"
    return done.returncode, done.stdout or done.stderr


# ---------- health ----------
def _get(url: str) -> tuple:
    """(status, headers, body), or (None, None, reason)."""
    if not url.startswith(("http://", "https://")):
        return None, None, "not a web address"
    try:
        with urllib.request.urlopen(url, timeout=10) as r:  # noqa: S310  checked above
            return r.status, r.headers, r.read(100_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read(100_000)
    except (OSError, ValueError) as exc:
        return None, None, type(exc).__name__


def health(args) -> list:
    status, _, body = _get(f"{args.api}/health/ready")
    if status is None:
        out = [(SKIP, "API", f"nothing answers at {args.api}")]
    else:
        try:
            checks = json.loads(body).get("checks", {})
        except (ValueError, AttributeError):
            checks = {}
        bad = [f"{name}: {value}" for name, value in checks.items() if value != "ok"]
        out = [(OK, "API", "database and storage answer") if status == 200 and checks and not bad else
               (FAIL, "API", ", ".join(bad) or f"answered {status}")]
    status, headers, _ = _get(args.web)
    if status is None:
        return [*out, (SKIP, "pages", f"nothing answers at {args.web}")]
    if status != 200:
        return [*out, (FAIL, "pages", f"answered {status}")]
    strict = "script-src 'self' 'nonce-" in (headers.get("Content-Security-Policy") or "")
    return [*out, (OK, "pages", "answer, and allow only their own scripts") if strict else (FAIL, "pages", "the Content-Security-Policy is missing")]


# ---------- backup ----------
def backup(args) -> list:
    """The newest backup: its age, and whether its files are the ones that were written. Restoring it is `scripts/backup.sh verify`."""
    folders = sorted(p.parent for p in args.backups.glob("*/manifest.json")) if args.backups.is_dir() else []
    if not folders:
        return [(WARN, "backup", f"none in {args.backups}")]
    newest = folders[-1]
    try:
        manifest = json.loads((newest / "manifest.json").read_text())
        made = datetime.strptime(newest.name[:17], "%Y-%m-%d_%H%M%S").replace(tzinfo=timezone.utc)
        for name, want in manifest["checksums"].items():
            with (newest / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != want:
                    return [(FAIL, "backup", f"{newest.name}: {name} is not the file that was written")]
    except (OSError, ValueError, KeyError) as exc:
        return [(FAIL, "backup", f"{newest.name} cannot be read ({type(exc).__name__})")]
    days = (datetime.now(timezone.utc) - made).days
    return [(OK if days <= MAX_BACKUP_DAYS else WARN, "backup", f"{newest.name}, {days} days old, files complete")]


# ---------- security ----------
def security(_args) -> list:
    out = []
    code, text = _run(sys.executable, "-m", "ruff", "check", "--quiet", "--output-format", "concise")
    out.append(_tool("insecure calls", code, text, "none found", "No module named ruff"))
    code, text = _run("gitleaks", "git", "--no-banner", "--redact", ".")
    out.append(_tool("secrets in the history", code, text, "none found"))
    ignored = re.findall(r"--ignore-vuln (\S+)", (ROOT / ".github/workflows/dependencies.yml").read_text())
    code, text = _run(sys.executable, "-m", "pip_audit", "--no-deps", "--disable-pip", "-r", "backend/requirements.lock",
                      *[x for i in ignored for x in ("--ignore-vuln", i)])
    out.append(_tool("Python packages", code, text, f"no known vulnerability ({len(ignored)} accepted, see docs/security.md)", "No module named pip_audit"))
    code, text = _run("npm", "audit", "--omit=dev", "--audit-level=moderate", cwd=ROOT / "frontend")
    out.append(_tool("JavaScript packages", code, text, "no known vulnerability"))
    return out


def _tool(name: str, code, text: str, good: str, missing: str = "\0") -> tuple:
    if code is None or missing in text:
        return SKIP, name, text.strip().splitlines()[-1] if code is None else missing.removeprefix("No module named ") + " is not installed"
    return (OK, name, good) if code == 0 else (FAIL, name, f"findings: run the tool to see them (exit code {code})")


# ---------- documents ----------
def _anchors(text: str) -> set:
    seen, out = {}, set(re.findall(r'<a (?:id|name)="([^"]+)"', text))
    for heading in re.findall(r"^#{1,6} (.+)$", text, flags=re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "").strip().lower()
        name = re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
        n = seen.get(name, 0)
        seen[name] = n + 1
        out.add(f"{name}-{n}" if n else name)
    return out


def _without_code(path: Path) -> str:
    return re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)


def broken_links(root: Path = ROOT) -> list:
    """Links between the project's documents that lead to no file or no heading."""
    files = [p for pattern in ("*.md", "docs/**/*.md", "backend/*.md", "frontend/*.md", "architecture/*.md") for p in sorted(root.glob(pattern))]
    out = []
    for file in files:
        for link in re.findall(r"\]\(([^)\s]+)\)", _without_code(file)):
            if re.match(r"[a-z]+:", link):
                continue
            path, _, anchor = link.partition("#")
            target = (file.parent / path).resolve() if path else file
            if not target.exists() or (anchor and target.suffix == ".md" and anchor not in _anchors(_without_code(target))):
                out.append(f"{file.relative_to(root)}: {link}")
    return out


def docs(_args) -> list:
    broken = broken_links()
    return [(FAIL, "links", "; ".join(broken[:5])) if broken else (OK, "links", "every link between the documents leads somewhere")]


# ---------- GitHub ----------
def _gh(*command: str):
    code, text = _run("gh", *command, seconds=60)
    try:
        return json.loads(text) if code == 0 else None
    except ValueError:
        return None


def ci(_args) -> list:
    code, commit = _run("git", "rev-parse", "HEAD")
    runs = _gh("run", "list", "--commit", commit.strip(), "--limit", "50", "--json", "name,status,conclusion,createdAt") if code == 0 else None
    if runs is None:
        return [(SKIP, "CI", "GitHub was not asked (gh is missing, not signed in, or offline)")]
    if not runs:
        return [(WARN, "CI", f"no run for {commit[:7]}")]
    latest = {}
    for run in sorted(runs, key=lambda r: r["createdAt"]):  # a repeated run replaces the one before it
        latest[run["name"]] = run
    return [(OK if r["conclusion"] == "success" else WARN if r["status"] != "completed" else FAIL, f"CI: {name}",
             f"{r['conclusion'] or r['status']} on {commit[:7]}") for name, r in sorted(latest.items())]


def release(_args) -> list:
    code, changed = _run("git", "status", "--porcelain")
    if code != 0:
        return [(SKIP, "release", "not a git folder")]
    out = [(WARN, "working folder", f"{len(changed.splitlines())} files not committed") if changed.strip() else (OK, "working folder", "nothing uncommitted")]
    code, ahead = _run("git", "rev-list", "--count", "@{upstream}..HEAD")
    out.append((SKIP, "pushed", "this branch has no remote") if code != 0 else
               (OK, "pushed", "GitHub has this commit, as far as this computer knows") if ahead.strip() == "0" else (WARN, "pushed", f"{ahead.strip()} commits are only here"))
    pull = _gh("pr", "view", "--json", "number,state,reviewDecision,reviews,headRefOid")
    if pull is None:
        out.append((SKIP, "review", "no pull request found, or GitHub was not asked"))
    else:
        # A review counts for the commit it was written about, and a comment is no approval.
        good = [r for r in pull["reviews"] if r["state"] == "APPROVED" and (r.get("commit") or {}).get("oid") == pull["headRefOid"]]
        out.append((OK, "review", f"#{pull['number']} is approved at its present commit") if good else
                   (WARN, "review", f"#{pull['number']} has no approval of its present commit"))
    branch = _gh("api", "repos/{owner}/{repo}/branches/main")
    out.append((SKIP, "protection of main", "GitHub was not asked") if branch is None else
               (OK, "protection of main", "on") if branch.get("protected") else (WARN, "protection of main", "off: anyone with write access can push to it"))
    return out


PARTS = {"health": health, "backup": backup, "security": security, "docs": docs, "ci": ci, "release": release}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Looks at SNAPTIX and says what needs a person. It only reads.")
    parser.add_argument("parts", nargs="*", metavar="PART", help=f"{', '.join(PARTS)}; default: all")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--web", default="http://localhost:3000")
    parser.add_argument("--backups", type=Path, default=Path.home() / "snaptix-backups", help="default: ~/snaptix-backups")
    parser.add_argument("--json", action="store_true", help="for another program")
    args = parser.parse_args(argv)
    if unknown := [p for p in args.parts if p not in PARTS]:
        parser.error(f"unknown part: {', '.join(unknown)}")
    started = time.time()
    results = [{"part": part, "result": result, "check": name, "says": says}
               for part in (args.parts or PARTS) for result, name, says in PARTS[part](args)]
    failed = any(r["result"] == FAIL for r in results)
    if args.json:
        print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seconds": round(time.time() - started, 1),
                          "failed": failed, "results": results}, indent=2))
    else:
        for r in results:
            print(f"{r['result']:5} {r['check']}: {r['says']}")
        print(f"\n{sum(r['result'] == FAIL for r in results)} failed, {sum(r['result'] == WARN for r in results)} need a look, "
              f"{sum(r['result'] == SKIP for r in results)} not checked.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
