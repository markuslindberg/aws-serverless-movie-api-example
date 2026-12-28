import argparse
import json
from pathlib import Path

from sam_template import TEMPLATE, load_template, portable_contract


def main():
    parser = argparse.ArgumentParser(description="Export the Movies API client contract as portable OpenAPI 3 JSON.")
    parser.add_argument("--template", type=Path, default=TEMPLATE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = load_template(args.template)["Resources"]["MovieRestApi"]["Properties"]["DefinitionBody"]
    document = json.dumps(portable_contract(source), ensure_ascii=False, indent=2) + "\n"
    if args.output is None:
        print(document, end="")
    else:
        args.output.write_text(document, encoding="utf-8")


if __name__ == "__main__":
    main()
