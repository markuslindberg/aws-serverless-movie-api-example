import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / f"scripts/{folder}") for folder in ("release", "smoke", "ci")]

import api
import deploy
import gates
import package


class ReleaseIntegrityTests(unittest.TestCase):
    def test_selected_bundle_checks_all_bytes_and_source(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            commit = "a" * 40
            repository = "owner/name"
            with ZipFile(source / "lambda.zip", "w") as archive:
                archive.writestr("MovieApi.deps.json", '{"libraries":{"Example/1.2.3":{"type":"package"}}}')
            (source / "openapi.yaml").write_text("openapi: 3.0.1\n", encoding="utf-8")
            package.dump(source / "template.json", {"Resources": {
                f"Function{i}": {"Type": package.FUNCTION_TYPE, "Properties": {"CodeUri": "lambda.zip"}}
                for i in range(9)
            }})
            package.dump(source / "metadata.json", {"format": 1, "commit": commit, "repository": repository})
            package.dump(source / "sbom.spdx.json", {"spdxVersion": "SPDX-2.3", "packages": [
                {"externalRefs": [{"referenceLocator": "pkg:nuget/Example@1.2.3"}]}
            ]})
            files = {path.name: path for path in source.iterdir()}
            package.dump(source / package.MANIFEST, {name: package.digest(path) for name, path in files.items()})
            files[package.MANIFEST] = source / package.MANIFEST
            bundle = root / "release.zip"
            package.write_zip(bundle, files)
            self.assertEqual(package.digest(bundle), package.verify(bundle, root / "good", commit, repository))
            with self.assertRaisesRegex(ValueError, "metadata mismatch"):
                package.verify(bundle, root / "wrong", "b" * 40, repository)
            (source / "lambda.zip").write_bytes(b"changed")
            package.write_zip(bundle, files)
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                package.verify(bundle, root / "changed", commit, repository)
            with ZipFile(bundle, "a") as archive:
                archive.writestr("../escaped", "unexpected")
            with self.assertRaisesRegex(ValueError, "Unexpected release archive"):
                package.verify(bundle, root / "path", commit, repository)

    def test_rejects_replacement_and_non_deployment_removal(self):
        def change(action, resource, name, **details):
            return {"ResourceChange": {"Action": action, "ResourceType": resource,
                                       "LogicalResourceId": name, **details}}

        deploy.ensure_safe([change("Modify", "AWS::Lambda::Function", "GetFunction", Replacement="False"),
                            change("Remove", "AWS::ApiGateway::Deployment", "MovieRestApiDeploymentabc123")])
        for unsafe in (
            change("Modify", "AWS::DynamoDB::Table", "MoviesTable", Replacement="Conditional"),
            change("Remove", "AWS::DynamoDB::Table", "MoviesTable"),
            change("Remove", "AWS::ApiGateway::Deployment", "UnrelatedDeployment"),
        ):
            with self.subTest(unsafe=unsafe), self.assertRaisesRegex(ValueError, "Unexpected resource"):
                deploy.ensure_safe([unsafe])

    def test_noop_requires_identical_installed_release(self):
        stage, stack, role = "dev", "movie-api-v2-dev", "cloudformation-role"
        account, region, commit, digest = "000000000000", "us-east-1", "a" * 40, "b" * 64
        change_id = f"arn:aws:cloudformation:{region}:{account}:changeSet/release-dev-example/id"
        tags = [{"Key": "ReleaseDigest", "Value": digest}, {"Key": "SourceCommit", "Value": commit}]
        change = {
            "ChangeSetId": change_id, "StackName": stack, "Description": deploy.description(commit, digest),
            "Parameters": [{"ParameterKey": "Stage", "ParameterValue": stage},
                           {"ParameterKey": "AttachSmokeRole", "ParameterValue": "true"}],
            "Tags": tags, "Status": "FAILED", "StatusReason": "The submitted information didn't contain changes.",
        }
        with patch.object(deploy, "aws", return_value=change), patch.object(deploy, "stack_details") as current:
            current.return_value = {"Tags": tags}
            result, no_op = deploy.inspect(stage, change_id, commit, digest, stack, role, account, region)
            self.assertEqual(change, result)
            self.assertTrue(no_op)
            current.return_value = {"Tags": [{"Key": "ReleaseDigest", "Value": "c" * 64}]}
            with self.assertRaisesRegex(ValueError, "already deployed identical candidate"):
                deploy.inspect(stage, change_id, commit, digest, stack, role, account, region)


class SmokeSafetyTests(unittest.TestCase):
    def test_production_uses_only_read_methods(self):
        endpoint = "https://abcde12345.execute-api.us-east-1.amazonaws.com/prod"
        with patch.object(api, "call", side_effect=[
            (403, {}, b""), (200, {}, b'{"status":"live"}'), (200, {}, b'{"status":"ready"}'),
            (200, {}, b'{"items":[]}'),
        ]) as call:
            api.promote_smoke("prod", endpoint, "us-east-1")
        self.assertEqual(["GET"] * 4, [request.args[2] for request in call.call_args_list])
        self.assertFalse(call.call_args_list[0].kwargs["signed"])

    def test_dev_cleans_up_with_a_fresh_tag_after_failure(self):
        endpoint = "https://abcde12345.execute-api.us-east-1.amazonaws.com/dev"
        movie_id = "0" * 26
        path = f"/movies/{movie_id}"
        with patch.object(api, "call", side_effect=[
            (403, {}, b""), (200, {}, b'{"status":"live"}'), (200, {}, b'{"status":"ready"}'),
            (200, {}, b'{"items":[]}'),
            (201, {"etag": '"old"', "location": path}, json.dumps({"movieId": movie_id}).encode()),
            (500, {}, b""), (200, {"etag": '"new"'}, b"{}"), (204, {}, b""),
        ]) as call:
            with self.assertRaisesRegex(ValueError, "detail: expected HTTP 200"):
                api.promote_smoke("dev", endpoint, "us-east-1")
        self.assertEqual(("GET", path), call.call_args_list[-2].args[2:])
        self.assertEqual(("DELETE", path), call.call_args.args[2:])
        self.assertEqual('"new"', call.call_args.kwargs["etag"])


class AnalysisGateTests(unittest.TestCase):
    def test_missing_failed_and_high_severity_analysis_cannot_pass(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            with self.assertRaisesRegex(SystemExit, "did not produce"):
                gates.sarif(root)
            run = {"tool": {"driver": {"name": "CodeQL", "rules": [{
                "id": "test/resource-guard", "properties": {"security-severity": "7.1"},
            }]}}, "invocations": [{"executionSuccessful": True}], "results": []}
            report = root / "csharp.sarif"
            package.dump(report, {"runs": [run]})
            gates.sarif(root)
            run["results"].append({"ruleId": "test/resource-guard", "level": "warning"})
            package.dump(report, {"runs": [run]})
            with self.assertRaisesRegex(SystemExit, "blocking CodeQL result"):
                gates.sarif(root)
            run["results"].clear()
            run["invocations"][0]["executionSuccessful"] = False
            package.dump(report, {"runs": [run]})
            with self.assertRaisesRegex(SystemExit, "invocation failed"):
                gates.sarif(root)


if __name__ == "__main__":
    unittest.main()
