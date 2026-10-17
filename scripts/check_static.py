"""Reject new diagnostics without moving the existing debt into prose."""
from __future__ import annotations

import argparse
import collections
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(tool: str, args: list[str]) -> str:
    command = [os.environ.get(tool.upper(), tool), *args]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    except OSError as error:
        raise RuntimeError(f"Install the pinned static tools before running {tool}: {error}") from error
    if result.returncode not in (0, 1):
        raise RuntimeError(f"{tool} could not analyze the project: {result.stdout}{result.stderr}")
    if result.returncode == 1 and not result.stdout.strip():
        raise RuntimeError(f"{tool} failed without diagnostics: {result.stderr}")
    return result.stdout


def collect() -> dict[str, collections.Counter[str]]:
    ruff = json.loads(run("ruff", ["check", "--select", "E9,F,B", "--output-format", "json", "."]))
    diagnostics = {"ruff": collections.Counter(
        f"{Path(item['filename']).relative_to(ROOT).as_posix()}:{item['code']}:{item['message']}"
        for item in ruff)}
    mypy = run("mypy", ["--python-executable", sys.executable, "--show-error-codes",
                         "--no-site-packages", "--ignore-missing-imports",
                         "--no-error-summary", "--no-pretty", "--no-color-output", "src/dramamuse"])
    diagnostics["mypy"] = collections.Counter()
    for line in mypy.splitlines():
        match = re.match(r"(.+?):\d+(?::\d+)?: error: (.+?)  \[([^]]+)\]$", line)
        if match:
            path, message, code = match.groups()
            diagnostics["mypy"][f"{path}:{code}:{message}"] += 1
        elif ": error:" in line:
            raise RuntimeError(f"Unrecognized mypy diagnostic, update the parser: {line}")
    shell = json.loads(run("shellcheck", ["-S", "warning", "-f", "json",
                                          *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "scripts").glob("*.sh"))]))
    diagnostics["shellcheck"] = collections.Counter(
        f"{item['file']}:SC{item['code']}:{item['message']}" for item in shell)
    return diagnostics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-baseline", action="store_true",
                        help="Explicitly snapshot debt; review the diff, never run this in CI")
    args = parser.parse_args()
    directory = ROOT / ".static-baseline"
    try:
        diagnostics = collect()
        if args.write_baseline:
            directory.mkdir(exist_ok=True)
            for tool, findings in diagnostics.items():
                (directory / f"{tool}.json").write_text(
                    json.dumps(dict(sorted(findings.items())), indent=2, ensure_ascii=False) + "\n")
            print("Baseline written. Review each diagnostic before committing.")
            return 0
        failed = False
        for tool, findings in diagnostics.items():
            baseline = collections.Counter(json.loads((directory / f"{tool}.json").read_text()))
            added = findings - baseline
            for finding, count in sorted(added.items()):
                print(f"NEW {tool} ({count}): {finding}")
            if added:
                failed = True
                print(f"Fix the NEW {tool} diagnostics above in their named files. "
                      "Do not increase .static-baseline to hide regressions.")
            print(f"{tool}: {sum(findings.values())} findings; {sum(added.values())} new; "
                  f"{sum((baseline - findings).values())} removed")
        return int(failed)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"Static check failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
