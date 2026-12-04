"""Configure and run a checked report on the selected data adapter."""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml
from llm_report_kit.snapshot import fetch_snapshot
from slmcp.actions import action_event, check_action
from slmcp.analyst import NewsRequest, openai_analyst
from slmcp.final_review import FinalReviews, start_revision
from slmcp.orchestrator import approve_outline, failure_message, read_json, start_run, write_json
from slmcp.server import build_server, setup_logging

from open_analyst.profile import load_profile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch-data", help="download and verify the public Krakatau snapshot")
    fetch.add_argument("--data-dir", type=Path, default=Path("data"))
    data = commands.add_parser("data-server", help="start the profile's data MCP service on loopback")
    data.add_argument("--port", type=int, default=8769)
    start = commands.add_parser("start", help="prepare an outline and evidence-linked brief")
    approve = commands.add_parser("approve-outline", help="approve the saved outline and run the checks")
    revise = commands.add_parser("start-revision", help="prepare an outline from a human change request")
    policy = commands.add_parser("action-check", help="evaluate a fixture without executing its action")
    policy.add_argument("fixture", type=Path)
    policy.add_argument("--trace", type=Path, help="write the redacted policy decision as a trace")

    for cmd in (start, approve, revise):
        cmd.add_argument("--run", type=Path, required=True)
        cmd.add_argument("--thinking-off", action="store_true")
    for cmd in (start, revise):
        cmd.add_argument("--mcp-url", default="http://127.0.0.1:8769/mcp")
    for key in ("keyword", "start", "end"):
        start.add_argument(f"--{key}", required=True)
    start.add_argument("--web-mcp-url")
    start.add_argument("--kb-mcp-url")
    revise.add_argument("--db", type=Path, required=True)
    revise.add_argument("--review-id", required=True)
    args = parser.parse_args(argv)
    if args.command not in ("fetch-data", "action-check") and args.profile is None:
        parser.error("Provide --profile before the subcommand")

    try:
        if args.command == "fetch-data":
            fetch_snapshot(args.data_dir)
            return 0
        if args.command == "action-check":
            fixture = read_json(args.fixture)
            action = fixture["action"]
            checked = fixture.get("checks_passed", False)
            result = check_action(action, checks_passed=checked, approved=fixture.get("approved"),
                                  current=fixture.get("current"))
            if args.trace:
                step = {"stage": "action", "event": "action_checked",
                        **action_event(action, result, checks_passed=checked)}
                write_json(args.trace, {"schema_version": 1, "steps": [step]})
            print(json.dumps(result))
            return 0 if result["decision"] == "allow" else 1
        profile = load_profile(args.profile)
        if args.command == "data-server":
            setup_logging()
            build_server(profile.config).run("streamable-http", host="127.0.0.1", port=args.port)
            return 0
        backend = profile.config.model
        endpoint_override = os.getenv("OPEN_ANALYST_BASE_URL")
        endpoint = endpoint_override or backend.endpoint
        model = os.getenv("OPEN_ANALYST_MODEL") or backend.name
        key = os.getenv("OPEN_ANALYST_API_KEY")
        if not endpoint_override and key is None:
            key = backend.api_key()
        chat = openai_analyst(endpoint, model, key, thinking_off=args.thinking_off)
        kit = (sys.executable, "-m", "open_analyst.render", "--profile", str(profile.path))
        folder = args.run.resolve()
        if args.command == "start":
            request = NewsRequest(args.keyword.strip(), args.start, args.end)
            trace = start_run(folder, request, args.mcp_url, kit, profile.data_dir, chat, model,
                              web_url=args.web_mcp_url, kb_url=args.kb_mcp_url, snapshot=profile.snapshot)
        elif args.command == "start-revision":
            reviews = FinalReviews(args.db)
            trace = start_revision(reviews, args.review_id, folder, args.mcp_url, kit,
                                   profile.data_dir, chat, model)
        else:
            trace = approve_outline(folder, kit, profile.data_dir, chat, model)
    except (ValueError, OSError, KeyError, TypeError, yaml.YAMLError, ExceptionGroup) as error:
        parser.exit(1, f"open-analyst: {failure_message(error)}\n")
    result = {"run_id": trace["run_id"], "status": trace["status"], "trace": str(folder / "trace.json")}
    print(json.dumps(result))
    return int(trace["status"] == "review_escalated")
