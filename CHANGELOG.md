# Changelog

## 0.2.0
- Adds an installed scheduler for daily checks, weekly exports, and offline replay with GDELT JSONL and synthetic social CSV.
- Queues validated alerts for exact-version human approval. Records one simulated delivery per approval in a local SQLite outbox.
- Bundles Social Listening MCP `main` (`af65d3b`) and a clean-install scheduled smoke test.

## 0.1.3
- First public release in this repository.
- Bundles llm-report-kit 0.1.2 (`2b65787`): source names in top stories (for example liputan6.com) are treated as labels, not as unsupported figures, in the report check.
- Bundles Social Listening MCP `main` (`09b312e`), unchanged from 0.1.2.

## 0.1.2
- Built from merged `main` of Social Listening MCP (`09b312e`) and llm-report-kit (`0679b7b`); replaced the 0.1.1 preview built from unmerged branches. Not published.
