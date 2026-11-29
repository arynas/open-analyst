"""Resolve the data adapter and attribution shared by MCP and the renderer."""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from llm_report_kit.snapshot import SNAPSHOT, snapshot_paths
from slmcp.config import Config, ConfigError, parse_config
from slmcp.orchestrator import PILOT_TZ


@dataclass(frozen=True)
class Profile:
    path: Path
    config: Config
    snapshot: str
    source_name: str
    source_url: str
    data_dir: Path


def load_profile(path):
    path = path.resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    config = parse_config(raw, path.parent)
    report = raw.get("report")
    required = {"snapshot", "source_name", "source_url"}
    if not isinstance(report, dict) or set(report) != required:
        raise ConfigError("report requires snapshot, source_name and source_url")
    snapshot, name, url = (report[key] for key in ("snapshot", "source_name", "source_url"))
    if not isinstance(snapshot, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", snapshot):
        raise ConfigError("report.snapshot must be a short dataset ID")
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or "\n" in name or "\r" in name:
        raise ConfigError("report.source_name must be a short source label")
    if not isinstance(url, str) or any(char.isspace() or char in "<>()\\" for char in url):
        raise ConfigError("report.source_url must be an HTTP(S) attribution link")
    origin = urlsplit(url)
    if origin.scheme not in ("http", "https") or not origin.hostname or origin.username or origin.password:
        raise ConfigError("report.source_url must be an HTTP(S) attribution link")
    if config.timezone != PILOT_TZ:
        raise ConfigError(f"The report workflow uses {PILOT_TZ} dates")

    data_dir = path.parent
    if snapshot == SNAPSHOT:
        data_dir = Path(config.data_source.paths[0]).parent if config.data_source.paths else data_dir
        verified = snapshot_paths(data_dir)
        if config.data_source.adapter != "jsonl" or tuple(map(Path, verified)) != tuple(
                Path(item).resolve() for item in config.data_source.paths):
            raise ConfigError("The public snapshot profile requires the verified JSONL files in order")
    return Profile(path, config, snapshot, name, url, data_dir)
