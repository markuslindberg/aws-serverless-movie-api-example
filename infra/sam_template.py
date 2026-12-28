import argparse
import json
from pathlib import Path
import time

import yaml


TEMPLATE = Path(__file__).with_name("template.yaml")
LOCAL_ENV = Path(__file__).with_name("local-settings.json")
AWS_PREFIX = "x-amazon-apigateway-"


class CfnLoader(yaml.SafeLoader):
    pass


def load_intrinsic(loader, name, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
        if name == "GetAtt":
            value = value.split(".", 1)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {name if name in {"Ref", "Condition"} else f"Fn::{name}": value}


CfnLoader.add_multi_constructor("!", load_intrinsic)


def load_template(path=TEMPLATE):
    return yaml.load(Path(path).read_text(encoding="utf-8"), Loader=CfnLoader)


def portable_contract(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "Ref" or key.startswith("Fn::"):
                raise ValueError(f"Unresolved deployment intrinsic in portable OpenAPI: {key}")
            if not key.startswith(AWS_PREFIX):
                result["example" if key == "x-movie-client-example" else key] = portable_contract(item)
        return result
    if isinstance(value, list):
        return [portable_contract(item) for item in value]
    return value


def local_table(template):
    properties = template["Resources"]["MoviesTable"]["Properties"]
    return {
        "TableName": local_environment()["MOVIES_TABLE"],
        **{key: properties[key] for key in ("BillingMode", "AttributeDefinitions", "KeySchema")},
    }


def local_environment():
    return json.loads(LOCAL_ENV.read_text(encoding="utf-8"))["Parameters"]


def ensure_local_table(schema):
    from botocore.config import Config
    from botocore.exceptions import ConnectionClosedError, ConnectionError, ReadTimeoutError
    from botocore.session import get_session

    client = get_session().create_client(
        "dynamodb",
        region_name="us-east-1",
        endpoint_url="http://127.0.0.1:8000",
        aws_access_key_id="local",
        aws_secret_access_key="local",
        config=Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}, proxies={}),
    )
    table_name = schema["TableName"]
    for attempt in range(30):
        try:
            try:
                table = client.describe_table(TableName=table_name)["Table"]
            except client.exceptions.ResourceNotFoundException:
                try:
                    client.create_table(**schema)
                except client.exceptions.ResourceInUseException:
                    pass
                table = client.describe_table(TableName=table_name)["Table"]
            break
        except (ConnectionClosedError, ConnectionError, ReadTimeoutError):
            if attempt == 29:
                raise
            time.sleep(1)

    for key in ("KeySchema", "AttributeDefinitions"):
        actual = {item["AttributeName"]: item for item in table[key]}
        expected = {item["AttributeName"]: item for item in schema[key]}
        if actual != expected:
            raise SystemExit(f"Local table {table_name} has a different {key}. Run local.sh down, then up.")
    print(f"DynamoDB Local table {table_name} is ready.")


def main():
    parser = argparse.ArgumentParser(description="Adapt the SAM template for local development.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("local-table", help="Print the DynamoDB Local create-table request")
    commands.add_parser("ensure-local-table", help="Ensure that DynamoDB Local has the template's table schema")
    local = commands.add_parser("local-sam", help="Point SAM Local at a locked .NET publish")
    local.add_argument("code_uri", type=Path)
    args = parser.parse_args()
    template = load_template()
    if args.command == "local-table":
        print(json.dumps(local_table(template)))
    elif args.command == "ensure-local-table":
        ensure_local_table(local_table(template))
    else:
        properties = template["Globals"]["Function"]
        properties["CodeUri"] = str(args.code_uri.resolve(strict=True))
        properties["Environment"]["Variables"].update(local_environment())
        print(yaml.safe_dump(template, sort_keys=False), end="")


if __name__ == "__main__":
    main()
