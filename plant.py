"""Brixero Plant: an order goes in, agents plan, test, write, review, commit and deliver it.

    python3 plant.py order-001      run one order from orders.json

The agents decide; this file enforces. Agents never touch the disk, git or a shell. They return
text, and the plant checks it, runs it and moves it to the next station or stops the line.
"""
import ast
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime

from agents import AgentError, ask

HERE = pathlib.Path(__file__).parent
RUNS, PRODUCT = HERE / "runs", HERE / "product"
STATIONS = ["plan", "tests", "code", "check", "review", "release"]
MAX_FIXES = 3
ALLOWED = {"bisect", "collections", "copy", "dataclasses", "datetime", "decimal", "enum", "fractions", "functools", "heapq", "itertools",
           "math", "operator", "re", "statistics", "string", "typing", "unittest", "__future__"}
BANNED = {"eval", "exec", "compile", "open", "input", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr", "breakpoint"}


class LineStopped(Exception):
    pass


def inspect(code, extra=()):
    """Refuse code that could reach outside the test bench. Returns a list of problems."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError) as e:
        return [f"does not parse: {e}"]
    bad = []
    for node in ast.walk(tree):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        bad += [f"import of {n or 'a relative module'} is not allowed" for n in names if n.split(".")[0] not in ALLOWED | set(extra)]
        if isinstance(node, ast.Name) and node.id in BANNED:
            bad.append(f"use of {node.id} is not allowed")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr != "__init__":
            bad.append(f"access to {node.attr} is not allowed")
    return bad


def bench(module, code, tests):
    """Run the tests in an empty folder, in a separate process, with no environment and a time limit."""
    runner = "import sys,unittest;sys.path.insert(0,'.');sys.dont_write_bytecode=True;unittest.main(module='test_%s',argv=['t'],verbosity=2)" % module
    with tempfile.TemporaryDirectory() as folder:
        (pathlib.Path(folder) / f"{module}.py").write_text(code)
        (pathlib.Path(folder) / f"test_{module}.py").write_text(tests)
        try:
            done = subprocess.run([sys.executable, "-I", "-c", runner], cwd=folder, env={}, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return False, 0, "the tests did not finish in 20 seconds"
    out = done.stderr[-6000:].replace(folder, "")
    ran = re.search(r"Ran (\d+) test", out)
    count = int(ran.group(1)) if ran else 0
    return done.returncode == 0 and count > 0 and "skipped" not in out, count, out


def git(*args):
    done = subprocess.run(["git", "-c", "user.name=Brixero Plant", "-c", "user.email=contact@brixero.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                          cwd=PRODUCT, capture_output=True, text=True)
    if done.returncode:
        raise LineStopped("git: " + done.stderr.strip()[:200])
    return done.stdout.strip()


def deliver(order, plan, code, tests, release):
    if not (PRODUCT / ".git").exists():
        PRODUCT.mkdir(exist_ok=True)
        git("init", "-q", "-b", "main")
    folder = PRODUCT / plan["module"]
    folder.mkdir(exist_ok=True)
    files = {f"{plan['module']}.py": code, f"test_{plan['module']}.py": tests, "NOTES.md": f"# {order['title']}\n\n{release['notes']}\n"}
    for name, text in files.items():
        (folder / name).write_text(text if text.endswith("\n") else text + "\n")
    git("add", "--", plan["module"])
    subject = " ".join(release["commit"].split())[:72]
    git("commit", "-q", "-m", subject, "-m", f"Order: {order['id']}", "--", plan["module"])
    package = HERE / "delivered" / f"{order['id']}-{plan['module']}.zip"
    package.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
        for name in files:
            z.write(folder / name, f"{plan['module']}/{name}")
    return {"commit": git("rev-parse", "--short", "HEAD"), "subject": subject, "package": package.name,
            "sha256": hashlib.sha256(package.read_bytes()).hexdigest(), "stat": git("show", "--stat", "--format=", "HEAD")}


def produce(order, agent=ask, save=lambda run: None):
    run = {"order": order, "started": datetime.now().isoformat(timespec="seconds"), "status": "running", "station": "plan", "log": [], "fixes": 0}
    clock = time.time()

    def note(station, who, text):
        run["station"] = station
        run["log"].append({"at": round(time.time() - clock), "station": station, "who": who, "text": text})
        save(run)

    def write(reason=None):
        context = {"specification": plan} if reason is None else {"specification": plan, "current_module": run["code"], "failure_report": reason}
        if reason is not None:
            run["fixes"] += 1
            if run["fixes"] > MAX_FIXES:
                raise LineStopped(f"not solved after {MAX_FIXES} fixes")
        note("code", "coder", "writing the module" if reason is None else "fixing the module")
        run["code"] = agent("coder", **context)["code"]
        note("code", "coder", f"{len(run['code'].splitlines())} lines written")

    def make_it_pass():
        while True:
            problems = inspect(run["code"])
            if problems:
                note("check", "plant", "blocked: " + problems[0])
                write("\n".join(problems))
                continue
            ok, count, run["output"] = bench(plan["module"], run["code"], run["tests"])
            note("check", "plant", f"{count} tests, all passed" if ok else f"{count} tests, some failed")
            if ok:
                run["passed"] = count
                return
            write(run["output"])

    try:
        note("plan", "planner", "reading the order")
        plan = run["plan"] = agent("planner", order=order["text"])
        if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", plan["module"]) or plan["module"] in ALLOWED or plan["module"].startswith("test_"):
            raise LineStopped("unsafe module name")
        note("plan", "planner", f"{len(plan['rules'])} rules agreed for {plan['module']}")
        note("tests", "tester", "writing tests before any code exists")
        run["tests"] = agent("tester", specification=plan)["code"]
        problems = inspect(run["tests"], extra=[plan["module"]])
        if problems:
            note("tests", "plant", "blocked: " + problems[0])
            run["tests"] = agent("tester", specification=plan, failure_report="\n".join(problems))["code"]
            problems = inspect(run["tests"], extra=[plan["module"]])
        if problems:
            raise LineStopped("tests blocked twice: " + problems[0])
        note("tests", "tester", "tests locked, the coder cannot change them")
        write()
        make_it_pass()
        while True:
            note("review", "reviewer", "reading the finished code")
            run["review"] = agent("reviewer", order=order["text"], specification=plan, code=run["code"], tests=run["tests"])
            if run["review"]["approved"]:
                note("review", "reviewer", "approved")
                break
            note("review", "reviewer", "sent back: " + str((run["review"]["notes"] or ["no reason given"])[0]))
            write("The reviewer rejected the module:\n" + "\n".join(map(str, run["review"]["notes"])))
            make_it_pass()
        note("release", "release", "writing the commit and delivery notes")
        run["release"] = agent("release", order=order["text"], specification=plan, code=run["code"])
        run["delivery"] = deliver(order, plan, run["code"], run["tests"], run["release"])
        run["status"] = "delivered"
        note("release", "release", f"commit {run['delivery']['commit']}, package {run['delivery']['package']}")
    except (AgentError, LineStopped) as e:
        run["status"] = "stopped"
        note(run["station"], "plant", "line stopped: " + str(e))
    run["seconds"] = round(time.time() - clock)
    save(run)
    return run


def saver(order_id):
    RUNS.mkdir(exist_ok=True)
    return lambda run: (RUNS / f"{order_id}.json").write_text(json.dumps(run, indent=1))


if __name__ == "__main__":
    wanted = next((o for o in json.loads((HERE / "orders.json").read_text()) if o["id"] == sys.argv[-1]), None)
    if not wanted:
        raise SystemExit(__doc__)
    keep, shown = saver(wanted["id"]), [0]

    def show(run):
        keep(run)
        for e in run["log"][shown[0]:]:
            print(f"{e['at']:>4}s  {e['station']:<8} {e['who']:<9} {e['text']}", flush=True)
        shown[0] = len(run["log"])

    raise SystemExit(produce(wanted, save=show)["status"] != "delivered")
