import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
ACTION_PIN = re.compile(r"(?:[A-Za-z0-9._/-]+@[0-9a-f]{40}|\./\.github/workflows/[^ ]+)")
LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^ )\n]+)(?: [\"'][^)\n]+[\"'])?\)")


def fail_if(errors):
    if errors:
        raise SystemExit("\n".join(errors))


def repository():
    import yaml

    files = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
    errors = []

    def check_pins(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "uses" and not ACTION_PIN.fullmatch(str(child)):
                    errors.append(f"{path}: unpinned action or workflow: {child}")
                check_pins(child, path)
        if isinstance(value, list):
            for child in value:
                check_pins(child, path)

    for path in files:
        check_pins(yaml.safe_load(path.read_text(encoding="utf-8")), path.relative_to(ROOT))
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "*.md"], cwd=ROOT, text=True
    ).split("\0")
    for name in filter(None, tracked):
        path = ROOT / name
        if not path.is_file():
            continue
        lines = re.sub(r"(?ms)^```.*?^```[^\n]*", "", path.read_text(encoding="utf-8"))
        for match in LINK.finditer(lines):
            target = urlsplit(match[1])
            if target.scheme or target.netloc or not target.path:
                continue
            destination = (path.parent / unquote(target.path)).resolve()
            if not destination.is_relative_to(ROOT) or not destination.exists():
                errors.append(f"{name}: missing repository link {match[1]}")
    fail_if(errors)


def sarif(directory):
    errors = []
    files = sorted(directory.glob("*.sarif"))
    if not files:
        raise SystemExit("CodeQL did not produce SARIF evidence")
    for path in files:
        document = json.loads(path.read_text(encoding="utf-8"))
        runs = document["runs"]
        if not runs:
            errors.append(f"{path.name}: no analysis run")
        for run in runs:
            driver = run["tool"]["driver"]
            if driver["name"] != "CodeQL":
                errors.append(f"{path.name}: unexpected analysis producer")
            for invocation in run.get("invocations", []):
                if invocation.get("executionSuccessful") is not True:
                    errors.append(f"{path.name}: analysis invocation failed")
                if any(n.get("level") == "error" for n in invocation.get("toolExecutionNotifications", [])):
                    errors.append(f"{path.name}: analysis reported a tool error")
            components = [driver, *run["tool"].get("extensions", [])]
            rules = {rule["id"]: rule for item in components for rule in item.get("rules", [])}
            for result in run["results"]:
                rule_id = result["ruleId"]
                rule = rules[rule_id]
                severity = float(rule.get("properties", {}).get("security-severity", 0))
                level = result.get("level", rule.get("defaultConfiguration", {}).get("level"))
                if severity >= 7 or level == "error":
                    errors.append(f"{path.name}: blocking CodeQL result {rule_id}")
    fail_if(errors)


def dependency_snapshot():
    if os.environ.get("GITHUB_REF") != "refs/heads/main" or os.environ.get("GITHUB_EVENT_NAME") != "push":
        raise SystemExit("Dependency inventory requires a trusted main push")
    raw = subprocess.check_output(["git", "ls-files", "-z", "--", "*packages.lock.json"], cwd=ROOT)
    paths = [ROOT / os.fsdecode(name) for name in raw.split(b"\0") if name]
    if not paths:
        raise SystemExit("No committed NuGet lock files to submit")
    manifests = {}
    for path in paths:
        name = path.relative_to(ROOT).as_posix()
        scope = "development" if name.startswith("test/") else "runtime"
        resolved = {}
        targets = json.loads(path.read_text(encoding="utf-8"))["dependencies"]
        for target in targets.values():
            def purl(package, entry):
                return f"pkg:nuget/{quote(package, safe='')}@{quote(entry['resolved'], safe='')}"

            def lookup(package):
                return next((key for key in target if key.casefold() == package.casefold()), None)

            for package, entry in target.items():
                if entry["type"] == "Project":
                    continue
                key = purl(package, entry)
                children = set()
                for child in entry.get("dependencies", {}):
                    match = lookup(child)
                    if match is None:
                        raise SystemExit(f"{name}: missing locked dependency {child}")
                    if target[match]["type"] != "Project":
                        children.add(purl(match, target[match]))
                previous = resolved.get(key, {})
                relationship = "direct" if entry["type"] == "Direct" or previous.get("relationship") == "direct" else "indirect"
                resolved[key] = {
                    "package_url": key, "relationship": relationship, "scope": scope,
                    "dependencies": sorted(children | set(previous.get("dependencies", []))),
                }
        manifests[name] = {"name": name, "file": {"source_location": name}, "resolved": resolved}
    print(json.dumps({
        "version": 0, "sha": os.environ["GITHUB_SHA"], "ref": os.environ["GITHUB_REF"],
        "job": {"id": os.environ["GITHUB_RUN_ID"], "correlator": "ci/nuget-locks"},
        "detector": {"name": "nuget-lock", "version": "1", "url": os.environ["GITHUB_SERVER_URL"] + "/" + os.environ["GITHUB_REPOSITORY"]},
        "scanned": datetime.now(timezone.utc).isoformat(timespec="seconds"), "manifests": manifests,
    }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("gate", choices=("repository", "sarif", "dependencies"))
    parser.add_argument("directory", nargs="?", type=Path)
    args = parser.parse_args()
    if args.gate == "repository":
        repository()
    elif args.gate == "sarif":
        sarif(args.directory)
    else:
        dependency_snapshot()
