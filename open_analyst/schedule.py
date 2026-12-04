"""Run the bundled scheduler with the installed renderer and alert queue."""

import sys
from pathlib import Path

from slmcp.scheduler import main as run_scheduler

from open_analyst.scheduler_scripts import render_frozen_report


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    script = Path(render_frozen_report.__file__).resolve()
    return run_scheduler(["--report-script", str(script), "--alert-review", *arguments])
