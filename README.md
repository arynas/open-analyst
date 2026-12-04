# Open Analyst

> Version 0.2.0 bundles Social Listening MCP `main` (`af65d3b`) and llm-report-kit 0.1.2 (`2b65787`). See [vendor sources](vendor/SOURCES.md) and the [changelog](CHANGELOG.md).

Turn a dataset into an evidence-linked brief and a checked PowerPoint/PDF report. The workflow collects data through MCP, waits for outline approval, renders and reviews the report, then asks a human to approve that exact version. The scheduler also runs daily checks, prepares weekly reports, and queues validated alerts for approval. Decisions, content hashes, and simulated delivery receipts are recorded locally.

## Install

Use Python 3.11 or newer and [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/) on macOS or Linux. On Linux, put `soffice` or `libreoffice` on `PATH`. Run the commands below from the repository root (or the extracted top-level directory of a release archive).

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/open-analyst fetch-data
```

The installer fetches Python dependencies from PyPI. The download command fetches and checksum-verifies the [public GDELT snapshot](https://github.com/arynas/Social-Listening-MCP/releases/tag/data-2026-10-v2). It covers 1 September through 14 October 2026 in Asia/Jakarta. The synthetic CSV is included.

Set `OPEN_ANALYST_BASE_URL` to your OpenAI-compatible API base, such as `http://127.0.0.1:8000/v1`, and set `OPEN_ANALYST_MODEL` to the model ID served there. For an authenticated endpoint, set `OPEN_ANALYST_API_KEY` through your environment or secret manager. The model receives relevant evidence for the report. The packaged profiles use news metadata only. Use `--thinking-off` on analysis and outline approval with an endpoint that supports the Qwen chat-template option.

## Run Krakatau

Start the local data MCP service in one terminal.

```sh
.venv/bin/open-analyst --profile profiles/gdelt.yaml data-server
```

In a second terminal, prepare and review the outline. Approve it after confirming the dates, figures and scope.

```sh
.venv/bin/open-analyst --profile profiles/gdelt.yaml start --run runs/krakatau \
  --keyword Krakatau --start 2026-09-01 --end 2026-09-14
cat runs/krakatau/outline/outline.md
cat runs/krakatau/analysis.json
.venv/bin/open-analyst --profile profiles/gdelt.yaml approve-outline --run runs/krakatau
```

Expect four slides, 1,976 headlines, a peak of 733 on 6 September, 14 chart entries, and three headline links. The package in `runs/krakatau/report` contains the PDF, PPTX, input, analysis and checks. A failed review routes findings through a bounded revision loop. Passing reports wait for final human approval.

### Out of coverage

Use the same server and profile with a new run and the dates 18–31 August 2026.

```sh
.venv/bin/open-analyst --profile profiles/gdelt.yaml start --run runs/out-of-coverage \
  --keyword Krakatau --start 2026-08-18 --end 2026-08-31
cat runs/out-of-coverage/outline/outline.md
.venv/bin/open-analyst --profile profiles/gdelt.yaml approve-outline --run runs/out-of-coverage
```

Expect a single coverage notice with no headline total or chart. This case takes the local coverage path and makes no model call.

### Switch to a CSV adapter

Start a data service for the CSV profile on a separate port.

```sh
.venv/bin/open-analyst --profile profiles/csv.yaml data-server --port 8775
```

In another terminal, select the same profile and point to that service.

```sh
.venv/bin/open-analyst --profile profiles/csv.yaml start --run runs/riverwatch \
  --mcp-url http://127.0.0.1:8775/mcp --keyword Riverwatch --start 2026-06-01 --end 2026-06-04
cat runs/riverwatch/outline/outline.md
.venv/bin/open-analyst --profile profiles/csv.yaml approve-outline --run runs/riverwatch
```

Expect six synthetic headlines and a peak of three on 2 June. To use other data, copy a profile and set `data_source.adapter`, `data_source.path`, and the three attribution fields under `report`. Relative dataset paths start at the profile directory. CSV and JSONL accept the same post model. The example uses `date`, `text`, `source`, `platform` and `url`. Use `data_source.columns` and `data_source.defaults` to map existing fields. Set `data_source.assume_tz` if timestamps are timezone-naive. Use `platform: news` for rows intended for this report workflow. The report calendar is Asia/Jakarta. The data tools and renderer use the same profile and the orchestrator compares their facts before taking an outline forward.

## Final approval

Publish the checked run to the local review service. Start the service in a terminal.

```sh
umask 077
.venv/bin/python -m slmcp.final_review publish --db runs/reviews.sqlite3 --run runs/krakatau
.venv/bin/python -m slmcp.final_review serve --db runs/reviews.sqlite3
```

Use the returned case ID to look up `get_analyst_final_review` on the Streamable HTTP MCP endpoint `http://127.0.0.1:8771/mcp`. In Open WebUI, register that endpoint, enable the tool for the model with native tool calling, and ask it for the review link for the case ID. Both the Open WebUI backend and browser need access to their respective endpoints. A standalone MCP client such as [MCP Inspector](https://github.com/modelcontextprotocol/inspector) can call the same tool.

Open the returned link in a browser to review the exact files. Approve, reject, or request changes. An approved version records one simulated delivery receipt. Keep the review service on loopback or a restricted tunnel. A case ID or review link grants access by possession.

After a change request, use a fresh run folder.

```sh
.venv/bin/open-analyst --profile profiles/gdelt.yaml start-revision \
  --db runs/reviews.sqlite3 --review-id "$CASE_ID" --run runs/krakatau-v2
cat runs/krakatau-v2/outline/outline.md
.venv/bin/open-analyst --profile profiles/gdelt.yaml approve-outline --run runs/krakatau-v2
.venv/bin/python -m slmcp.final_review publish --db runs/reviews.sqlite3 \
  --review-id "$CASE_ID" --run runs/krakatau-v2
```

For a revision on a different data MCP port, supply its `--mcp-url`. The same case ID opens the replacement, which needs fresh approval. A stale version cannot record a receipt. Add `--web-mcp-url` or `--kb-mcp-url` to `start` for optional contextual evidence. When present, the checked bundle includes a cited brief.

## Replay scheduled alerts and weekly reports

After installation and snapshot download, run the combined GDELT JSONL and synthetic social CSV schedule. Replay uses fixed model replies and requires no model endpoint or API key. The replay range contains closed WIB dates. Daily checks use the previous closed day and weekly reports use the previous Monday through Sunday.

```sh
umask 077
.venv/bin/open-analyst-schedule --config profiles/schedule.yaml --output runs/scheduled \
  replay --start 2026-09-08 --end 2026-10-14 --responses examples/scheduler/responses.json
```

Expect 370 daily checks, 21 alerts ready for approval, and 10 checked weekly reports awaiting approval. Rerunning against the same output skips the 380 completed jobs. Alert traces show the relevance, materiality and economy decisions. Validation traces contain the checked draft or a reason it was held.

Copy [the schedule](profiles/schedule.yaml) to change the watchlist, source or policy. `sources.<id>.config` points to an adapter configuration. The bundled GDELT profile uses `jsonl` and [the scheduled Riverwatch fixture](examples/scheduler/riverwatch.yaml) uses `csv`. Set `topics`, `report_topic`, `kinds`, `daily_at` and `weekly_at` per profile. The two times are in `Asia/Jakarta`. `alert_filter: {}` enables defaults. Set keys such as `min_distinct_sources`, `max_per_day`, `max_per_topic_week` and `excluded_context` to adjust the thresholds and context rules. Configuration paths are relative to their YAML files. Start a fresh output directory after changing replay inputs or policy. Use `tick` in place of `replay` to process jobs due now, and set the model endpoint, name and credential variable in each source config for live model calls.

Start the loopback alert review server. Run the commands below in the same shell so the client and service share the review key.

```sh
export SLMCP_ALERT_REVIEW_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(40))')"
.venv/bin/python -m slmcp.alert_review --db runs/scheduled/alerts.sqlite3 serve --port 8783 &
```

Read the drafts and their exact version and digest before approving one.

```sh
.venv/bin/python - <<'PY'
import os
from slmcp.alert_review import alert_request

for draft in alert_request("http://127.0.0.1:8783", os.environ["SLMCP_ALERT_REVIEW_KEY"]):
    print(draft["id"], draft["version"], draft["digest"], draft["state"], "\n", draft["text"], "\n")
PY
```

Set `ALERT_ID`, `ALERT_VERSION` and `ALERT_DIGEST` to the displayed values you reviewed. Submit your decision in the same shell. The service returns the SQLite receipt once validation, version, digest, and the action checker pass.

```sh
.venv/bin/python - "$ALERT_ID" "$ALERT_VERSION" "$ALERT_DIGEST" <<'PY'
import os
import sys
from slmcp.alert_review import alert_request

alert, version, digest = sys.argv[1:]
review = alert_request("http://127.0.0.1:8783", os.environ["SLMCP_ALERT_REVIEW_KEY"], alert,
                       decision={"operation": "approve", "version": int(version), "digest": digest})
print(review["receipt"])
PY
```

The decision values `reject` and `changes` close or return the draft. Supply a `note` for `changes`. Stage a revised sentence from `alert-validation/<id>.json` using `slmcp.alert_review stage` with the same database and an alternate `--choice`. The new version requires separate approval. Repeating an approval returns the original receipt. Weekly reports are already in `runs/scheduled/final-reviews.sqlite3` and use the [final review service](#final-approval).

Both services default to `--delivery outbox`. `email`, `slack` and `whatsapp` are disabled adapter selections. Services exit if one of those selections is requested, including when credentials are present. Local outbox rows contain the approved text or report manifest, its SHA-256, the destination label, and the receipt time. Keep the review key and state directory private.

Run the scheduled smoke test from the template directory to reproduce the replay, both approvals, rejected and stale alert checks, and retries without duplicate outbox rows.

```sh
.venv/bin/python smoke_schedule.py --out runs/schedule-smoke
```

## The action checker and on-demand smoke test

The checker evaluates an action's kind, target, and scope before execution. The only delivery executor records a
simulated receipt for a checked alert or report and its current approved version and digest. The final review
service records the decision before that receipt. Read the action decisions for a case with:

```sh
.venv/bin/python -m slmcp.final_review action-trace --db runs/reviews.sqlite3 --review-id "$CASE_ID"
```

Deletion and proposed code execution are blocked. External delivery, including sending to a list,
is escalated for separate review. That decision holds execution even when a report was approved.
An outstanding report check or human approval also holds execution. The action trace contains the
decision, its reason, outstanding approval requirements, and scope counts.

The fixture CLI evaluates policy and can save a trace. Each file is synthetic. Its current version and approval fields
are for the fixture evaluation. Actual final review derives approval state from the selected report
version and the human review form.

```sh
mkdir -p runs
.venv/bin/open-analyst action-check examples/actions/approved.json
.venv/bin/open-analyst action-check examples/actions/blocked.json
.venv/bin/open-analyst action-check examples/actions/external-escalation.json --trace runs/escalation.json
```

Blocked and escalated decisions return exit status 1. Use `python -m slmcp.replay --run RUN_DIR
--recheck` with the installed template to replay a saved run and run the local report checker.

Run the clean smoke test after installation, snapshot download, and model setup. It starts private loopback services on temporary ports, checks the three reports, exercises the final approval forms, and verifies that only the approved version records a simulated receipt.

```sh
.venv/bin/python smoke.py --out runs/clean-smoke
```

Pass `--thinking-off` to the smoke runner for a compatible Qwen endpoint. See [vendor sources](vendor/SOURCES.md) for the source revisions. Code is MIT-licensed. The [GDELT Project](https://www.gdeltproject.org/) retains its data attribution. The synthetic CSV rows are original fixture data.
