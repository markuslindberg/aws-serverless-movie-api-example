import os
import sys
from pathlib import Path
from xml.etree import ElementTree


results = Path(sys.argv[1])
trx = list(results.glob("*.trx"))
coverage = list(results.glob("*/coverage.cobertura.xml"))
if len(trx) != 1 or len(coverage) != 1:
    raise SystemExit("Missing or ambiguous TRX/Cobertura evidence")
counters = ElementTree.parse(trx[0]).find(".//{*}Counters")
tests = int(counters.attrib["executed"])
stats = ElementTree.parse(coverage[0]).getroot().attrib
line = int(stats["lines-covered"]) / int(stats["lines-valid"])
branch = int(stats["branches-covered"]) / int(stats["branches-valid"])
report = ["### Test evidence", "", "| Executed | Line coverage | Branch coverage |",
          "| ---: | ---: | ---: |", f"| {tests} | {line:.2%} | {branch:.2%} |"]
if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(summary, "a", encoding="utf-8") as stream:
        stream.write("\n".join(report) + "\n")
else:
    print("\n".join(report))
if tests == 0:
    raise SystemExit("No tests executed")
if line < .887 or branch < .650:
    raise SystemExit("Coverage regressed below the measured floor: 88.7% line / 65.0% branch")
