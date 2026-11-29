"""Run the existing outline, renderer and checks with a configured adapter."""

import argparse
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_report_kit.cli import render_checked_report, write_json, write_outline
from llm_report_kit.verify import audit
from slmcp.analyst import NewsRequest, PilotError
from slmcp.config import build_adapter
from slmcp.orchestrator import read_json
from slmcp.report import build_report_inputs

from open_analyst.profile import load_profile


def report_inputs(profile, request):
    inputs = build_report_inputs(build_adapter(profile.config), profile.config, request.keyword,
                                 request.start, request.end, snapshot=profile.snapshot)
    return {"request": asdict(request), "attribution": source_attribution(profile), **inputs}


def source_attribution(profile):
    return {"name": profile.source_name, "url": profile.source_url}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    outline = commands.add_parser("outline")
    build = commands.add_parser("build")
    check = commands.add_parser("check")
    for cmd in (outline, build, check):
        cmd.add_argument("--out", type=Path, required=True)
    for cmd in (outline, build):
        cmd.add_argument("--data-dir", type=Path, required=True)
    for key in ("keyword", "start", "end"):
        outline.add_argument(f"--{key}", required=True)
    for cmd in (build, check):
        cmd.add_argument("--inputs", type=Path, required=True)
    check.add_argument("--pptx", type=Path, required=True)
    check.add_argument("--pdf", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        profile = load_profile(args.profile)
        if args.command == "check":
            inputs = read_json(args.inputs)
            if inputs.get("attribution") != source_attribution(profile):
                raise PilotError("The report attribution differs from the approved input")
            result = audit(inputs, args.pptx, args.pdf, profile.source_url)
            write_json(args.out, result)
            return int(result["status"] != "pass")
        if args.data_dir.resolve() != profile.data_dir.resolve():
            raise PilotError("The report data directory must match the selected profile")
        approved = read_json(args.inputs) if args.command == "build" else None
        request = (NewsRequest(**approved["request"]) if approved is not None else
                   NewsRequest(args.keyword, args.start, args.end))
        inputs = report_inputs(profile, request)
        if approved is not None and inputs != approved:
            raise PilotError("The source or report settings changed after outline approval")
        out = args.out.resolve()
        if out.exists():
            raise PilotError("Choose a new report output directory")
        out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out.parent, prefix=".render-") as temp:
            work = Path(temp)
            staged = work / "output"
            staged.mkdir()
            if approved is None:
                write_outline(inputs, staged, profile.source_name, profile.source_url)
            else:
                render_checked_report(inputs, staged, work, profile.source_name, profile.source_url)
            staged.rename(out)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"open-analyst renderer: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
