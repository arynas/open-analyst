"""Build the release archive from the template and the pinned vendor source files."""

import argparse
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    out = args.out or ROOT.parent / f"{project['name']}-{project['version']}.zip"
    names = ("LICENSE", "README.md", "CHANGELOG.md", "pyproject.toml", "smoke.py", "smoke_schedule.py",
             "package.py")
    files = {ROOT / name for name in names}
    for folder, suffixes in (
        ("open_analyst", {".py"}), ("profiles", {".yaml"}), ("examples", {".csv", ".json", ".yaml"}),
        ("vendor", {".py", ".md"}),
    ):
        files.update(path for path in (ROOT / folder).rglob("*")
                     if path.is_file() and (path.suffix in suffixes or path.name == "LICENSE"))
    assert ROOT / "vendor/social-listening-mcp/slmcp/orchestrator.py" in files
    assert ROOT / "vendor/social-listening-mcp/scripts/render_frozen_report.py" in files
    assert ROOT / "vendor/llm-report-kit/src/llm_report_kit/cli.py" in files
    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out, "w") as archive:
        for path in sorted(files):
            info = ZipInfo("open-analyst/" + path.relative_to(ROOT).as_posix())
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    print(out)


if __name__ == "__main__":
    main()
