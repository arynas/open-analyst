"""Verify the installed Open Analyst package from public and synthetic inputs."""

import argparse
import asyncio
import hashlib
import json
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from slmcp.actions import execute_checked_action

BIN = Path(sys.executable).with_name("open-analyst")
CASES = (
    ("krakatau", "gdelt", "Krakatau", "2026-09-01", "2026-09-14", 1976, 733, "2026-09-06", 4, 14),
    ("out-of-coverage", "gdelt", "Krakatau", "2026-08-18", "2026-08-31", None, None, None, 1, 0),
    ("different-adapter", "csv", "Riverwatch", "2026-06-01", "2026-06-04", 6, 3, "2026-06-02", 4, 4),
)


def run(command, *args):
    result = subprocess.run([*command, *map(str, args)], capture_output=True, text=True, timeout=240,
                            check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Command failed")
    return json.loads(result.stdout)


@contextmanager
def server(log, command, *args, browser=False, env=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    argv = [*command, *map(str, args), "--port", str(port)]
    if browser:
        argv.extend(("--browser-url", origin))
    with log.open("w", encoding="utf-8") as stream:
        child = subprocess.Popen(argv, stdout=stream, stderr=stream, env=env)
        try:
            for _ in range(150):
                if child.poll() is not None:
                    raise RuntimeError(f"The server stopped. See {log}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError(f"The server did not start. See {log}")
            yield origin
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


async def lookup(origin, review_id):
    async with streamable_http_client(origin + "/mcp") as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            reply = await session.call_tool("get_analyst_final_review", {"review_id": review_id})
            assert not reply.is_error and len(reply.content) == 1
            return json.loads(reply.content[0].text)


def approve_version(origin, review, digest):
    form = urlencode({"action": "approve", "digest": digest, "note": "Clean setup simulation"})
    req = Request(review["review_url"], data=form.encode(), method="POST", headers={"Origin": origin})
    with urlopen(req, timeout=15) as response:
        assert response.status == 200


def run_case(args, case, mcp_origin, final_cli, review_origin, db):
    label, profile, keyword, start, end, total, peak, peak_date, slides, days = case
    cli = [str(BIN), "--profile", f"profiles/{profile}.yaml"]
    folder = args.out / label
    backend_flags = ["--thinking-off"] if args.thinking_off else []
    draft = run(cli, "start", "--run", folder, "--keyword", keyword, "--start", start, "--end", end,
                "--mcp-url", mcp_origin + "/mcp", *backend_flags)
    assert draft["status"] == "awaiting_outline_approval"
    assert not (folder / "report").exists()
    checked = run(cli, "approve-outline", "--run", folder, *backend_flags)
    assert checked["status"] == "awaiting_final_approval"
    saved = folder / "report"
    result = json.loads((saved / "check_report.json").read_text())
    facts = result["expected"]
    expected_peak = None if peak is None else {"at": peak_date, "count": peak}
    assert (facts["total"], facts["peak"], facts["slides"], facts["daily_chart_points"]) == (
        total, expected_peak, slides, days)
    assert facts["data_available"] is (total is not None)
    assert facts["headline_links"] == (3 if total is not None else 0)
    assert result["status"] == "pass" and result["issues"] == []
    analysis = json.loads((saved / "analysis.json").read_text())
    assert analysis["status"] == ("draft" if total is not None else "abstained")
    assert bool(analysis["attempts"]) is (total is not None)
    trace = json.loads((folder / "trace.json").read_text())
    assert [step["tool"] for step in trace["steps"] if step["event"] == "tool_call"] == [
        "news_recap", "entity_trend"]
    inputs = json.loads((saved / "report-inputs.json").read_text())
    assert trace["snapshot"] == inputs["query"]["snapshot"]
    if profile == "csv":
        assert inputs["attribution"]["name"] == "Synthetic Riverwatch fixture"
        assert trace["snapshot"] == "synthetic-riverwatch-v1"

    published = run(final_cli, "publish", "--db", db, "--run", folder)
    review = asyncio.run(lookup(review_origin, published["review_id"]))
    assert review["state"] == checked["status"] and review["receipt"] is None
    with urlopen(review["review_url"], timeout=15) as result:
        assert b"Awaiting final approval" in result.read()

    for name in ("report.pdf", "report.pptx"):
        with urlopen(review["review_url"] + "/" + name, timeout=15) as result:
            assert result.read() == (saved / name).read_bytes()
    try:
        wrong_digest = "0" * 64
        approve_version(review_origin, review, wrong_digest)
    except HTTPError as error:
        assert error.code == 409
    else:
        raise AssertionError("The form accepted an approval for the wrong digest")
    assert run(final_cli, "status", "--db", db, "--review-id", published["review_id"])["receipt"] is None
    audit_args = ("action-trace", "--db", db, "--review-id", published["review_id"])
    blocked, = run(final_cli, *audit_args)["steps"]
    assert blocked["decision"] == "block" and blocked["code"] == "approval_mismatch"
    approve_version(review_origin, review, review["digest"])
    current = asyncio.run(lookup(review_origin, published["review_id"]))
    assert current["state"] == "approved"
    receipt = current["receipt"]
    assert receipt["mode"] == "simulation" and receipt["digest"] == review["digest"]
    assert receipt["artifacts"] == {f"report/{name}": hashlib.sha256((saved / name).read_bytes()).hexdigest()
                                    for name in ("report.pdf", "report.pptx")}
    approve_version(review_origin, review, review["digest"])
    repeated = run(final_cli, "status", "--db", db, "--review-id", published["review_id"])
    assert repeated["receipt"] == receipt
    action_trace = run(final_cli, *audit_args)["steps"]
    assert [step["decision"] for step in action_trace] == ["block", "allow"]
    assert action_trace[-1]["digest"] == receipt["digest"]
    print(f"{label}: {slides} slides, {total} headlines, checks pass, simulated approval verified",
          flush=True)
    return {"profile": profile, "facts": facts, "model_calls": bool(analysis["attempts"]),
            "checks": "pass", "analysis_review": json.loads((saved / "review.json").read_text())["status"],
            "wrong_digest_status": 409, "final_state": current["state"], "receipt": receipt,
            "action_trace": action_trace}


def check_action_fixtures(output):
    output.mkdir()
    results = {}
    fixtures = Path(__file__).resolve().parent / "examples/actions"
    for path in sorted(fixtures.glob("*.json")):
        fixture = json.loads(path.read_text())
        expected = fixture["expected"]
        trace = output / path.name
        process = subprocess.run([str(BIN), "action-check", str(path), "--trace", str(trace)],
                                 capture_output=True, text=True, timeout=30, check=False)
        decision = json.loads(process.stdout)
        assert decision["decision"] == expected and decision["code"] == fixture["expected_code"]
        assert process.returncode == int(expected != "allow")

        observed, effects = [], []

        def simulate(result, audit=observed, calls=effects):
            assert audit and audit[0]["decision"] == result["decision"]
            calls.append("simulated receipt")
            return calls[0]

        result, receipt = execute_checked_action(fixture["action"], checks_passed=fixture["checks_passed"],
                                                 approved=fixture["approved"], current=fixture.get("current"),
                                                 record=observed.append, simulate=simulate)
        assert result == decision
        step, = json.loads(trace.read_text())["steps"]
        assert step == {"stage": "action", "event": "action_checked", **observed[0]}
        assert len(effects) == int(expected == "allow")
        assert (receipt is not None) == (expected == "allow")
        results[path.stem] = {**decision, "simulated_effects": len(effects)}
    assert {"allow", "block", "escalate"} == {row["decision"] for row in results.values()}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--thinking-off", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    db = args.out / "final-reviews.sqlite3"
    final_cli = [sys.executable, "-m", "slmcp.final_review"]
    summary = {"cases": {}, "action_policy": check_action_fixtures(args.out / "action-traces")}
    with ExitStack() as stack:
        origins = {name: stack.enter_context(server(args.out / f"{name}.log", [str(BIN)],
                                                    "--profile", f"profiles/{name}.yaml", "data-server"))
                   for name in ("gdelt", "csv")}
        review = stack.enter_context(server(args.out / "review.log", final_cli, "serve",
                                            "--db", db, browser=True))
        for case in CASES:
            summary["cases"][case[0]] = run_case(args, case, origins[case[1]], final_cli, review, db)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print("All clean-setup cases and action fixtures passed.")


if __name__ == "__main__":
    main()
