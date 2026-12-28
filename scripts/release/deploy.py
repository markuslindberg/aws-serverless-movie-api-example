import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from package import digest, dump, lambda_resources


def aws(*args, waiter=False):
    command = ["aws", "--no-cli-pager", "--output", "json", *args]
    result = subprocess.run(command, capture_output=True, text=True, timeout=3300)
    if result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed: {result.stderr.strip()}")
    return None if waiter else json.loads(result.stdout or "{}")


def settings(stage):
    account, region = os.environ["AWS_ACCOUNT_ID"], os.environ["AWS_REGION"]
    if not re.fullmatch(r"[0-9]{12}", account) or not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+", region):
        raise ValueError("Invalid deployment account or region")
    if aws("sts", "get-caller-identity")["Account"] != account or os.environ.get("AWS_DEFAULT_REGION") != region:
        raise ValueError("Unexpected AWS identity or configured region")
    return f"movie-api-v2-{stage}", account, region


def stack_details(stack):
    try:
        values = aws("cloudformation", "describe-stacks", "--stack-name", stack)["Stacks"]
    except RuntimeError as error:
        if "(ValidationError)" in str(error) and f"Stack with id {stack} does not exist" in str(error):
            return None
        raise
    if len(values) != 1 or values[0]["StackName"] != stack:
        raise ValueError("Unexpected stack result")
    return values[0]


def stage_object(bucket, account, key, path):
    with path.open("rb") as stream:
        checksum = base64.b64encode(hashlib.file_digest(stream, "sha256").digest()).decode()
    try:
        aws("s3api", "put-object", "--bucket", bucket, "--key", key, "--body", str(path),
            "--if-none-match", "*", "--checksum-sha256", checksum, "--expected-bucket-owner", account)
    except RuntimeError as error:
        if "(PreconditionFailed)" not in str(error):
            raise
    stored = aws("s3api", "head-object", "--bucket", bucket, "--key", key,
                 "--checksum-mode", "ENABLED", "--expected-bucket-owner", account)
    if stored.get("ChecksumSHA256") != checksum or stored.get("ContentLength") != path.stat().st_size:
        raise ValueError(f"Staged object differs from the verified release: {key}")
    version = stored.get("VersionId")
    if not version or version == "null":
        raise ValueError("A versioned release bucket is required")
    return version


def description(commit, release):
    return f"movie-api release sha256:{release} source:{commit}"


def ensure_safe(changes):
    for item in changes:
        change = item["ResourceChange"]
        action, name, resource = change["Action"], change["LogicalResourceId"], change["ResourceType"]
        expected_deployment = resource == "AWS::ApiGateway::Deployment" and re.fullmatch(
            r"MovieRestApiDeployment[a-fA-F0-9]+", name)
        if action in ("Add", "Modify") and change.get("Replacement", "False") == "False":
            continue
        if action == "Remove" and expected_deployment:
            continue
        raise ValueError(f"Unexpected resource action/replacement: {action} {name} ({resource})")


def record(message):
    print(message)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(message + "\n")


def outputs(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        for key, value in values.items():
            if "\n" in value or "\r" in value:
                raise ValueError(f"Invalid multiline workflow output: {key}")
            stream.write(f"{key}={value}\n")


def inspect(stage, change_id, commit, release, stack, role, account, region):
    expected_prefix = f"arn:aws:cloudformation:{region}:{account}:changeSet/release-{stage}-"
    if not change_id.startswith(expected_prefix):
        raise ValueError("Change set is outside the expected deployment account or region")
    info = aws("cloudformation", "describe-change-set", "--stack-name", stack, "--change-set-name", change_id)
    if (info["ChangeSetId"] != change_id or info["StackName"] != stack or info.get("RoleARN") not in (None, role)
            or info.get("Description") != description(commit, release)):
        raise ValueError("Change set does not match the reviewed release")
    parameters = {item["ParameterKey"]: item.get("ParameterValue") for item in info["Parameters"]}
    tags = {item["Key"]: item["Value"] for item in info["Tags"]}
    if parameters.get("Stage") != stage or parameters.get("AttachSmokeRole") != "true" \
            or tags.get("ReleaseDigest") != release or tags.get("SourceCommit") != commit:
        raise ValueError("Unexpected change set parameters or release tags")
    if info["Status"] == "FAILED" and any(reason in info.get("StatusReason", "").lower() for reason in (
        "didn't contain changes", "no updates are to be performed"
    )):
        current = stack_details(stack)
        if current is None or {"ReleaseDigest": release, "SourceCommit": commit}.items() - {
            item["Key"]: item["Value"] for item in current["Tags"]
        }.items():
            raise ValueError("No-op is permitted only for an already deployed identical candidate")
        return info, True
    if info["Status"] != "CREATE_COMPLETE" or info["ExecutionStatus"] != "AVAILABLE" or not info.get("Changes"):
        raise ValueError(f"Change set is not executable/complete: {info['Status']} {info.get('StatusReason', '')}")
    ensure_safe(info["Changes"])
    return info, False


def plan(stage, commit, release, verified_dir, bundle):
    stack, account, region = settings(stage)
    bucket = os.environ["RELEASE_BUCKET"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Expected a DNS-compatible release bucket name without dots")
    if digest(bundle) != release:
        raise ValueError("Candidate bytes do not match reviewed digest")
    role = f"arn:aws:iam::{account}:role/{stack}-cloudformation"
    prefix = f"releases/{release}"
    stage_object(bucket, account, f"{prefix}/release.zip", bundle)
    key = f"{prefix}/lambda.zip"
    version = stage_object(bucket, account, key, verified_dir / "lambda.zip")
    template = json.loads((verified_dir / "template.json").read_text(encoding="utf-8"))
    for function in lambda_resources(template):
        if function["CodeUri"] != "lambda.zip":
            raise ValueError("Unexpected Lambda artifact reference")
        function["CodeUri"] = {"Bucket": bucket, "Key": key, "Version": version}
    staged = verified_dir / "staged-template.json"
    dump(staged, template)
    key = f"{prefix}/template.json"
    version = stage_object(bucket, account, key, staged)
    template_url = f"https://{bucket}.s3.{region}.amazonaws.com/{key}?versionId={quote(version, safe='')}"

    current = stack_details(stack)
    if current and current["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"}:
        raise ValueError(f"Stack requires operator attention: {current['StackStatus']}")
    kind = "UPDATE" if current else "CREATE"
    parameters = ["ParameterKey=Stage,ParameterValue=" + stage, "ParameterKey=AttachSmokeRole,ParameterValue=true"]
    if current and any(p["ParameterKey"] == "AlarmTopicArn" for p in current["Parameters"]):
        parameters.append("ParameterKey=AlarmTopicArn,UsePreviousValue=true")
    if stage == "prod" and current and current.get("EnableTerminationProtection") is not True:
        raise ValueError("An owner must enable termination protection on the existing production stack")
    name = f"release-{stage}-{release[:12]}-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    created = aws("cloudformation", "create-change-set", "--stack-name", stack, "--change-set-name", name,
                  "--change-set-type", kind, "--role-arn", role, "--template-url", template_url,
                  "--description", description(commit, release), "--capabilities", "CAPABILITY_NAMED_IAM",
                  "--parameters", *parameters, "--tags", f"Key=ReleaseDigest,Value={release}",
                  f"Key=SourceCommit,Value={commit}")
    change_id = created["Id"]
    try:
        aws("cloudformation", "wait", "change-set-create-complete", "--stack-name", stack,
            "--change-set-name", change_id, waiter=True)
    except RuntimeError as error:
        # Describe below distinguishes an identical no-op from a failed plan.
        print(error)
    info, no_op = inspect(stage, change_id, commit, release, stack, role, account, region)
    dump(Path(".ci/change-set.json"), info)
    record(f"### {stage} change set\nStack: `{info['StackId']}`\n\n"
           f"Change set: `{change_id}`\n\nSource: `{commit}`\n\nPackage: `sha256:{release}`\n")
    if no_op:
        record("Identical candidate already installed: no changes.")
    for item in info.get("Changes", []):
        change = item["ResourceChange"]
        record(f"- `{change['Action']}` `{change['LogicalResourceId']}` "
               f"({change['ResourceType']}; replacement: {change.get('Replacement', 'n/a')})")
    outputs(change_id=change_id, kind=kind)


def apply(stage, commit, release, change_id, kind):
    stack, account, region = settings(stage)
    role = f"arn:aws:iam::{account}:role/{stack}-cloudformation"
    info, no_op = inspect(stage, change_id, commit, release, stack, role, account, region)
    if not no_op:
        before = stack_details(stack)
        expected_statuses = {"REVIEW_IN_PROGRESS"} if kind == "CREATE" else {
            "CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"}
        if before is None or before["StackId"] != info["StackId"] or before["StackStatus"] not in expected_statuses:
            raise ValueError("The reviewed stack changed before execution")
        aws("cloudformation", "execute-change-set", "--stack-name", stack, "--change-set-name", change_id)
        waiter = "stack-create-complete" if kind == "CREATE" else "stack-update-complete"
        aws("cloudformation", "wait", waiter, "--stack-name", stack, waiter=True)
    current = stack_details(stack)
    if current["StackId"] != info["StackId"] or current["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        raise ValueError("Did not observe successful deployment of the reviewed stack")
    tags = {item["Key"]: item["Value"] for item in current["Tags"]}
    if tags.get("ReleaseDigest") != release or tags.get("SourceCommit") != commit:
        raise ValueError("Deployed stack lacks reviewed release identity")
    results = {item["OutputKey"]: item["OutputValue"] for item in current["Outputs"]}
    api_id, endpoint, table = (results[name] for name in ("ApiId", "ApiEndpoint", "TableName"))
    expected = f"https://{api_id}.execute-api.{region}.amazonaws.com/{stage}"
    if not re.fullmatch(r"[a-z0-9]{10}", api_id) or endpoint.rstrip("/") != expected or table != f"{stack}-movies":
        raise ValueError("Named stack outputs are outside the reviewed environment")
    alarms = aws("cloudwatch", "describe-alarms", "--alarm-name-prefix", f"{stack}-")["MetricAlarms"]
    if not alarms or any(alarm["StateValue"] == "ALARM" for alarm in alarms):
        raise ValueError("No expected CloudWatch alarms found, or one or more already in ALARM")
    outputs(api_endpoint=expected, table_name=table)
    record(f"Deployed `{current['StackId']}` with `sha256:{release}`. "
           f"Named outputs: `ApiEndpoint={expected}`, `TableName={table}`. "
           f"Observed {len(alarms)} alarms and no `ALARM` state.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    cmd = parser.add_subparsers(dest="command", required=True)
    plan_parser, apply_parser = cmd.add_parser("plan"), cmd.add_parser("apply")
    for sub in (plan_parser, apply_parser):
        sub.add_argument("stage", choices=("dev", "prod"))
        sub.add_argument("commit")
        sub.add_argument("digest")
    plan_parser.add_argument("verified", type=Path)
    plan_parser.add_argument("bundle", type=Path)
    apply_parser.add_argument("change_id")
    apply_parser.add_argument("kind", choices=("CREATE", "UPDATE"))
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.commit) or not re.fullmatch(r"[a-f0-9]{64}", args.digest):
        parser.error("Expected a complete source commit and SHA-256 digest")
    if args.command == "plan":
        plan(args.stage, args.commit, args.digest, args.verified, args.bundle)
    else:
        apply(args.stage, args.commit, args.digest, args.change_id, args.kind)
