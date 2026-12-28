import fnmatch
import json
from pathlib import Path
import subprocess
import sys
import unittest


INFRA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INFRA))

from sam_template import load_template, local_table, portable_contract


ROUTES = {
    ("get", "/movies"): "List",
    ("post", "/movies"): "Create",
    ("get", "/movies/{movieId}"): "Get",
    ("put", "/movies/{movieId}"): "Replace",
    ("delete", "/movies/{movieId}"): "Delete",
    ("get", "/movies/{movieId}/characters"): "Characters",
    ("get", "/movies/{movieId}/directors"): "Directors",
    ("get", "/health/live"): "Live",
    ("get", "/health/ready"): "Ready",
}
EXPECTED_TABLE_ACTIONS = {
    "List": {"Query"},
    "Create": {"BatchGetItem", "PutItem"},
    "Get": {"GetItem"},
    "Replace": {"GetItem", "BatchGetItem", "PutItem", "DeleteItem"},
    "Delete": {"GetItem", "DeleteItem"},
    "Characters": {"GetItem"},
    "Directors": {"GetItem"},
    "Live": set(),
    "Ready": {"GetItem"},
}
ARN_ROOT = "arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${MovieRestApi}/"


def as_list(value):
    return value if isinstance(value, list) else [value]


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = load_template()
        cls.resources = cls.template["Resources"]
        cls.openapi = cls.resources["MovieRestApi"]["Properties"]["DefinitionBody"]

    def test_routes_are_signed_and_connect_to_scoped_proxy_invocations(self):
        operations = {(method, path): operation
                      for path, methods in self.openapi["paths"].items()
                      for method, operation in methods.items() if method != "parameters"}
        self.assertEqual(set(operations), set(ROUTES))
        self.assertEqual(self.openapi["components"]["securitySchemes"]["AWS_IAM"]["x-amazon-apigateway-authtype"], "awsSigv4")
        for key, handler in ROUTES.items():
            with self.subTest(route=key):
                method, path = key
                operation = operations[key]
                self.assertEqual(operation["security"], [{"AWS_IAM": []}])
                integration = operation["x-amazon-apigateway-integration"]
                self.assertEqual((integration["type"], integration["httpMethod"]), ("aws_proxy", "POST"))
                self.assertIn("${" + handler + "Function.Arn}/invocations", integration["uri"]["Fn::Sub"])
                permission = self.resources[handler + "Invoke"]["Properties"]
                self.assertEqual(permission["FunctionName"], {"Ref": handler + "Function"})
                self.assertEqual(permission["Action"], "lambda:InvokeFunction")
                self.assertEqual(permission["Principal"], "apigateway.amazonaws.com")
                arn_path = path.replace("{movieId}", "*")
                self.assertEqual(permission["SourceArn"]["Fn::Sub"], f"{ARN_ROOT}${{Stage}}/{method.upper()}{arn_path}")

        functions = {name for name, value in self.resources.items() if value["Type"] == "AWS::Serverless::Function"}
        self.assertEqual(functions, {handler + "Function" for handler in ROUTES.values()})
        globals_ = self.template["Globals"]["Function"]
        self.assertEqual(globals_["Runtime"], "dotnet10")
        self.assertEqual(globals_["CodeUri"], "../src/MovieApi")
        self.assertEqual(globals_["Environment"]["Variables"], {"MOVIES_TABLE": {"Ref": "MoviesTable"}})
        for handler in ROUTES.values():
            properties = self.resources[handler + "Function"]["Properties"]
            self.assertEqual(properties["Handler"], f"MovieApi::MovieApi.Http.Functions::{handler}")
            self.assertNotIn("Events", properties)  # SAM would also generate wildcard-stage permissions.

    def test_invoke_policies_isolate_stage_roles_and_health(self):
        self.assertEqual(self.template["Parameters"]["Stage"]["AllowedValues"], ["dev", "prod"])
        for caller, condition in {"Reader": "AttachProdReader", "Writer": "AttachDevWriter", "Health": "HasSmokeRole"}.items():
            with self.subTest(caller=caller):
                policy = self.resources[caller + "InvokePolicy"]["Properties"]
                self.assertEqual(policy["Roles"]["Fn::If"], [condition, [{"Fn::Sub": "${AWS::StackName}-smoke"}], {"Ref": "AWS::NoValue"}])
                statement, = policy["PolicyDocument"]["Statement"]
                self.assertEqual((statement["Effect"], statement["Action"]), ("Allow", "execute-api:Invoke"))
                resources = [resource["Fn::Sub"] for resource in statement["Resource"]]
                self.assertTrue(all(resource.startswith(ARN_ROOT + "${Stage}/") for resource in resources))
                for (method, path), handler in ROUTES.items():
                    arn = ARN_ROOT + "${Stage}/" + method.upper() + path.replace("{movieId}", "01J00000000000000000000001")
                    allowed = any(fnmatch.fnmatchcase(arn, pattern) for pattern in resources)
                    expected = {
                        "Reader": method == "get" and not path.startswith("/health"),
                        "Writer": path.startswith("/movies"),
                        "Health": path.startswith("/health"),
                    }[caller]
                    self.assertEqual(allowed, expected, handler)
                    self.assertFalse(any(fnmatch.fnmatchcase(arn.replace("${Stage}", "other"), pattern) for pattern in resources), handler)
                self.assertEqual(self.template["Outputs"][caller + "InvokePolicyArn"]["Value"], {"Ref": caller + "InvokePolicy"})

    def test_runtime_roles_only_allow_required_table_operations(self):
        for handler, expected in EXPECTED_TABLE_ACTIONS.items():
            with self.subTest(handler=handler):
                properties = self.resources[handler + "Function"]["Properties"]
                self.assertEqual(properties["Role"], {"Fn::GetAtt": [handler + "Role", "Arn"]})
                self.assertEqual(properties["LoggingConfig"]["LogGroup"], {"Ref": handler + "Logs"})
                role = self.resources[handler + "Role"]["Properties"]
                self.assertNotIn("ManagedPolicyArns", role)
                statements = role["Policies"][0]["PolicyDocument"]["Statement"]
                actual = set()
                for statement in statements:
                    for action in as_list(statement["Action"]):
                        service, verb = action.split(":")
                        if service == "dynamodb":
                            self.assertEqual(statement["Resource"], {"Fn::GetAtt": ["MoviesTable", "Arn"]})
                            actual.add(verb)
                            if verb in {"PutItem", "DeleteItem"}:
                                self.assertEqual(statement["Condition"], {
                                    "ForAnyValue:StringEquals": {"dynamodb:EnclosingOperation": "TransactWriteItems"},
                                })
                            elif handler in {"List", "Ready"}:
                                condition = statement["Condition"]
                                self.assertEqual(condition["Null"], {"dynamodb:LeadingKeys": "false"})
                                if handler == "Ready":
                                    self.assertEqual(condition["ForAllValues:StringEquals"], {"dynamodb:LeadingKeys": "HEALTH"})
                                else:
                                    self.assertEqual(condition["ForAllValues:StringLike"], {"dynamodb:LeadingKeys": ["CATALOG", "GENRE#*"]})
                        elif service == "logs":
                            self.assertEqual(statement["Resource"], {"Fn::GetAtt": [handler + "Logs", "Arn"]})
                            self.assertIn(verb, {"CreateLogStream", "PutLogEvents"})
                        else:
                            self.assertIn(action, {"xray:PutTraceSegments", "xray:PutTelemetryRecords"})
                self.assertEqual(actual, expected)

    def test_local_store_uses_deployed_schema_without_provisioning_features(self):
        table = self.resources["MoviesTable"]
        self.assertEqual(table["DeletionPolicy"], "Retain")
        self.assertEqual(table["UpdateReplacePolicy"], "Retain")
        production_only = {"Fn::If": ["IsProduction", True, False]}
        self.assertEqual(table["Properties"]["DeletionProtectionEnabled"], production_only)
        self.assertEqual(table["Properties"]["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"], production_only)
        self.assertTrue(table["Properties"]["SSESpecification"]["SSEEnabled"])
        self.assertNotIn("GlobalSecondaryIndexes", table["Properties"])
        self.assertEqual(local_table(self.template), {
            "TableName": "movies-local",
            "BillingMode": "PAY_PER_REQUEST",
            "AttributeDefinitions": [{"AttributeName": "PK", "AttributeType": "S"}, {"AttributeName": "SK", "AttributeType": "S"}],
            "KeySchema": [{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        })

    def test_export_is_deterministic_portable_and_keeps_referenced_contract(self):
        command = [sys.executable, "-B", str(INFRA / "export-openapi.py")]
        first = subprocess.check_output(command, cwd=INFRA)
        self.assertEqual(first, subprocess.check_output(command, cwd=INFRA.parent))
        exported = json.loads(first)
        self.assertNotIn("x-amazon-apigateway", first.decode())
        self.assertNotIn("Fn::", first.decode())
        self.assertEqual(exported, portable_contract(self.openapi))

        def verify_refs(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "$ref":
                        self.assertTrue(value.startswith("#/"))
                        target = exported
                        for part in value[2:].split("/"):
                            target = target[part]
                        self.assertIsInstance(target, dict)
                    else:
                        verify_refs(value)
            elif isinstance(node, list):
                for value in node:
                    verify_refs(value)

        verify_refs(exported)
        example = exported["paths"]["/movies"]["post"]["requestBody"]["content"]["application/json"]["example"]
        self.assertEqual(example, json.loads((INFRA / "local-seed.json").read_text(encoding="utf-8")))
        with self.assertRaisesRegex(ValueError, "Unresolved deployment intrinsic"):
            portable_contract({"Ref": "UnresolvedResource"})

    def test_observability_excludes_payload_and_tracks_every_runtime(self):
        api = self.resources["MovieRestApi"]["Properties"]
        self.assertTrue(api["TracingEnabled"])
        settings, = api["MethodSettings"]
        self.assertEqual((settings["LoggingLevel"], settings["DataTraceEnabled"]), ("OFF", False))
        access_log = json.loads(api["AccessLogSetting"]["Format"].replace("$context.status", "200"))
        self.assertEqual(set(access_log), {
            "requestId", "extendedRequestId", "integrationRequestId", "traceId", "method", "route",
            "status", "latencyMs", "integrationMs", "responseType",
        })
        expected = {name + "Function" for name in ROUTES.values()}
        for name in ["RuntimeFailures", "RuntimeThrottling", "RuntimeDuration"]:
            dimensions = {dimension["Value"]["Ref"]
                          for metric in self.resources[name]["Properties"]["Metrics"] if "MetricStat" in metric
                          for dimension in metric["MetricStat"]["Metric"]["Dimensions"]}
            self.assertEqual(dimensions, expected)
        self.assertIsInstance(json.loads(self.resources["OperationsDashboard"]["Properties"]["DashboardBody"]["Fn::Sub"])["widgets"], list)


if __name__ == "__main__":
    unittest.main()
