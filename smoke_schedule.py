"""Exercise replay, authenticated review and the local outbox using the installed package."""
import argparse
import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen

from slmcp.alert_review import AlertError, alert_request

from smoke import approve_version, check_action_fixtures, lookup, run, server

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
SCHEDULE = Path(PYTHON).with_name("open-analyst-schedule")
GDELT, CSV = "data-2026-10-v2", "riverwatch-csv"


def expect_hold(operation, code, status=409):
    try:
        operation()
    except AlertError as error:
        assert (error.code, error.status) == (code, status)
    else:
        raise AssertionError(f"The service accepted an action that should return {code}")


def cases(output):
    daily, weekly = {}, {}
    for path in (output / "jobs").glob("*/result.json"):
        result = json.loads(path.read_text())
        job = result["job"]
        key = (job["source"], job["start"])
        if job["task"] == "daily":
            daily[(*key, job["topic"])] = result
        else:
            assert result["state"] == "awaiting_final_approval"
            files = path.parent / "report"
            check = json.loads((files / "check_report.json").read_text())
            assert check["status"] == "pass" and check["issues"] == []
            for ext in ("pdf", "pptx"):
                artifact = files / f"report.{ext}"
                assert artifact.is_file()
                expected = result["artifacts"][f"report/{artifact.name}"]
                assert hashlib.sha256(artifact.read_bytes()).hexdigest() == expected
            weekly[key] = result["job_id"], check["expected"]
    assert len(daily) == 370 and len(weekly) == 10
    assert Counter(source for source, _ in weekly) == {GDELT: 5, CSV: 5}
    assert daily[CSV, "2026-10-13", "krakatau"]["coverage"] == "missing"
    assert daily[CSV, "2026-10-14", "krakatau"]["coverage"] == "baseline_incomplete"
    return weekly


def verify_outbox(db, receipts):
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT id,version,digest,receipt,content FROM outbox").fetchall()
        assert set(receipts) == {row[0] for row in rows}
        for item, version, digest, receipt, content in rows:
            saved = json.loads(receipt)
            assert saved == receipts[item] and saved["mode"] == "simulation"
            assert (saved["version"], saved["digest"]) == (version, digest)
            assert hashlib.sha256(content.encode()).hexdigest() == saved["content_sha256"]
    return len(rows)


def review_alerts(output):
    db = output / "alerts.sqlite3"
    command = [PYTHON, "-m", "slmcp.alert_review", "--db", str(db)]
    key = secrets.token_urlsafe(40)
    env = os.environ | {"SLMCP_ALERT_REVIEW_KEY": key}
    with server(output / "alert-service.log", command, "serve", env=env) as origin:
        expect_hold(lambda: alert_request(origin, "incorrect-review-key"), "review_access_denied", 403)
        inbox = alert_request(origin, key)
        assert len(inbox) == 21
        assert all(row["state"] == "awaiting_approval" and row["receipt"] is None for row in inbox)
        assert verify_outbox(db, {}) == 0

        def pick(source, kind, day):
            row, = (row for row in inbox if row["draft"]["kind"] == kind
                    and row["draft"]["scope"]["source"] == source and row["draft"]["scope"]["end"] == day
                    and (kind == "data_missing" or row["draft"]["scope"]["topic"] == "krakatau"))
            return row

        def decide(view, operation, note=""):
            return alert_request(origin, key, view["id"], decision={
                "operation": operation, "version": view["version"], "digest": view["digest"], "note": note,
            })

        volume = pick(GDELT, "volume", "2026-09-08")
        negative = pick(CSV, "negative", "2026-09-12")
        gap = pick(CSV, "data_missing", "2026-10-13")
        rejected = pick(GDELT, "volume", "2026-10-09")
        assert "Label sentimen" in negative["text"]
        assert gap["draft"]["figures"] == {}
        assert decide(rejected, "reject")["state"] == "rejected"
        expect_hold(lambda: decide(rejected, "approve"), "alert_closed")
        assert decide(negative, "changes", "Use the second checked sentence.")["state"] == "changes_requested"
        trace = output / "alert-validation" / (negative["id"] + ".json")
        assert run(command, "stage", trace, "--choice", "1")["version"] == 2
        expect_hold(lambda: decide(negative, "approve"), "version_mismatch")
        assert verify_outbox(db, {}) == 0

        revised = alert_request(origin, key, negative["id"])
        assert revised["version"] == 2 and revised["digest"] != negative["digest"]
        receipts = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            for view in (volume, revised, gap):
                results = list(pool.map(lambda item: decide(item, "approve"), [view] * 4))
                receipt = results[0]["receipt"]
                assert all(response["receipt"] == receipt for response in results)
                assert receipt["target"] == "local_alert_outbox" and receipt["version"] == view["version"]
                assert receipt["content_sha256"] == hashlib.sha256(view["text"].encode()).hexdigest()
                receipts[view["id"]] = receipt
        assert verify_outbox(db, receipts) == 3
        with closing(sqlite3.connect(db)) as conn:
            actions = conn.execute("SELECT detail FROM events WHERE event='action_checked'").fetchall()
            assert [json.loads(row[0])["decision"] for row in actions] == ["allow"] * 3
        print("GDELT volume v1, CSV negative v2 and CSV data gap v1 approved. Three receipts.", flush=True)
        return {"status": 200, "outbox_rows": 3, "rejected_status": 409, "stale_status": 409,
                "unauthenticated_status": 403, "approvals_per_alert": 4}


def review_weekly(output, weekly):
    db = output / "final-reviews.sqlite3"
    command = [PYTHON, "-m", "slmcp.final_review"]
    assert verify_outbox(db, {}) == 0
    receipts = {}
    summaries = {}
    with server(output / "report-service.log", command, "serve", "--db", db, browser=True) as origin:
        for source in (GDELT, CSV):
            review_id, expected = weekly[source, "2026-09-07"]
            review = asyncio.run(lookup(origin, review_id))
            assert review["state"] == "awaiting_final_approval" and review["receipt"] is None
            with urlopen(review["review_url"], timeout=15) as response:
                page = response.read()
                assert b"2026-09-07 through 2026-09-13" in page
                link_label = b"checked post links" if source == CSV else b"checked headline links"
                assert link_label in page
            for _ in range(2):
                approve_version(origin, review, review["digest"])
            approved = asyncio.run(lookup(origin, review_id))
            assert approved["state"] == "approved"
            receipt = approved["receipt"]
            assert receipt["target"] == "local_receipt"
            for name, digest in receipt["artifacts"].items():
                with urlopen(review["review_url"] + "/" + Path(name).name, timeout=15) as response:
                    assert hashlib.sha256(response.read()).hexdigest() == digest
            receipts[review_id] = receipt
            summaries[source] = {"slides": expected["slides"], "total": expected["total"],
                                 "receipt_version": receipt["version"]}
    assert verify_outbox(db, receipts) == 2
    print("Weekly approval: GDELT news and synthetic CSV social, two receipts.", flush=True)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    output = args.out.resolve()
    output.mkdir(parents=True)
    command = [str(SCHEDULE), "--config", str(ROOT / "profiles/schedule.yaml"), "--output", str(output),
               "replay", "--start", "2026-09-08", "--end", "2026-10-14", "--responses",
               str(ROOT / "examples/scheduler/responses.json")]
    print("Replaying GDELT JSONL and synthetic social CSV.", flush=True)
    first = run(command)
    assert first == {"alert_drafts_ready": 21, "alert_queue_ready": 21, "alerts_held": 27,
                     "alerts_passed": 21, "awaiting_final_approval": 10, "checked": 370}
    print(json.dumps(first, sort_keys=True), flush=True)
    repeated = run(command)
    assert repeated == {"alert_drafts_ready": 21, "alert_queue_ready": 21, "alerts_held": 27,
                        "alerts_passed": 21, "skipped": 380}
    print(json.dumps(repeated, sort_keys=True), flush=True)
    weekly = cases(output)
    summary = {
        "replay": first, "replay_again": repeated, "alerts": review_alerts(output),
        "weekly": review_weekly(output, weekly),
        "policy_fixtures": len(check_action_fixtures(output / "actions")),
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Scheduled clean-setup checks passed.", flush=True)


if __name__ == "__main__":
    main()
