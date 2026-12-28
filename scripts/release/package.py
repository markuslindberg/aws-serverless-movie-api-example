import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


FILES = {"lambda.zip", "template.json", "openapi.yaml", "sbom.spdx.json", "metadata.json"}
MANIFEST = "checksums.json"
FUNCTION_TYPE = "AWS::Serverless::Function"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path, document):
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_zip(path, files):
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, file in sorted(files.items()):
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            entry.external_attr = (0o100644 if name.endswith((".dll", ".json", ".yaml", ".zip"))
                                   else file.stat().st_mode) << 16
            archive.writestr(entry, file.read_bytes())


def lambda_resources(template):
    functions = [resource["Properties"] for resource in template["Resources"].values()
                 if resource["Type"] == FUNCTION_TYPE]
    if len(functions) != 9:
        raise ValueError(f"Expected nine packaged functions, got {len(functions)}")
    return functions


def load_template(path):
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    def intrinsic(loader, name, node):
        if isinstance(node, yaml.ScalarNode):
            value = loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            value = loader.construct_sequence(node, deep=True)
        else:
            value = loader.construct_mapping(node, deep=True)
        if name == "GetAtt" and isinstance(value, str):
            value = value.split(".", 1)
        return {name if name in {"Ref", "Condition"} else f"Fn::{name}": value}

    Loader.add_multi_constructor("!", intrinsic)
    return yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)


def prepare(template_path, output, include_untracked=False):
    template = load_template(template_path)
    functions = [resource for resource in template["Resources"].values() if resource["Type"] == FUNCTION_TYPE]
    for function in functions:
        function["Properties"]["CodeUri"] = "source"
        function.setdefault("Metadata", {})["BuildMethod"] = "makefile"
    template["Globals"]["Function"].pop("CodeUri", None)
    source = output.parent / "source"
    source.mkdir(parents=True, exist_ok=False)
    files = ["git", "ls-files", "-z"]
    if include_untracked:
        files += ["--cached", "--others", "--exclude-standard"]
    tracked = subprocess.check_output([*files, "--", "src/MovieApi", "global.json",
                                       "Directory.Build.props", "Directory.Build.targets",
                                       "Directory.Packages.props", "NuGet.config", "NuGet.Config", "nuget.config",
                                       ".editorconfig"])
    for name in sorted(set(filter(None, tracked.split(b"\0")))):
        file = Path(os.fsdecode(name))
        if include_untracked and not file.is_file():
            continue
        target = source / file
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)
    shutil.copyfile("scripts/ci/package.mk", source / "Makefile")
    dump(output, template)


def build(template_path, openapi, output, commit, repository):
    work = output.parent / "package-inputs"
    work.mkdir(parents=True, exist_ok=False)
    template = load_template(template_path)
    for resource in template["Resources"].values():
        if resource["Type"] == FUNCTION_TYPE and "Metadata" in resource:
            for key in ("BuildMethod", "BuildProperties", "SamResourceId"):
                resource["Metadata"].pop(key, None)
            if not resource["Metadata"]:
                del resource["Metadata"]
    directories = set()
    handlers = set()
    source_root = template_path.resolve().parent
    for function in lambda_resources(template):
        directory = (source_root / function["CodeUri"]).resolve()
        if not directory.is_relative_to(source_root) or not directory.is_dir():
            raise ValueError(f"Unexpected SAM build output: {directory}")
        directories.add(directory)
        handlers.add((directory, function["Handler"]))
        function["CodeUri"] = "lambda.zip"
    for directory, handler in sorted(handlers):
        subprocess.run(["dotnet", "run", "--file", "scripts/ci/inspect-handler.cs", "--", str(directory), handler],
                       check=True)
    payloads = [{path.relative_to(directory).as_posix(): path
                 for path in directory.rglob("*") if path.is_file()} for directory in sorted(directories)]
    if any(path.is_symlink() for payload in payloads for path in payload.values()):
        raise ValueError("Unexpected symlink in SAM build output")
    first = payloads[0]
    signature = {name: digest(path) for name, path in first.items()}
    if not signature or any(signature != {name: digest(path) for name, path in payload.items()}
                            for payload in payloads[1:]):
        raise ValueError("Functions do not share an identical Lambda payload")
    if sum(path.stat().st_size for path in first.values()) > 250 * 1024 * 1024:
        raise ValueError("Lambda payload exceeds the uncompressed ZIP quota")
    zipped = work / "lambda.zip"
    write_zip(zipped, first)
    expanded = work / "expanded"
    with ZipFile(zipped) as archive:
        archive.extractall(expanded)
    sbom = work / "sbom.spdx.json"
    subprocess.run(["syft", "scan", f"dir:{expanded}", "--source-name", "MovieApi.Lambda",
                    "--source-version", commit, "-o", f"spdx-json={sbom}"], check=True,
                   env={**os.environ, "SYFT_CHECK_FOR_APP_UPDATE": "false"})
    validate_sbom(sbom, zipped)
    dump(work / "template.json", template)
    dump(work / "metadata.json", {"format": 1, "commit": commit, "repository": repository})
    files = {name: work / name for name in FILES}
    files["openapi.yaml"] = openapi
    dump(work / MANIFEST, {name: digest(path) for name, path in files.items()})
    write_zip(output, {**files, MANIFEST: work / MANIFEST})


def validate_sbom(path, zipped):
    sbom = json.loads(path.read_text(encoding="utf-8"))
    packages = {
        unquote(ref["referenceLocator"].split("?", 1)[0].removeprefix("pkg:nuget/")).casefold()
        for package in sbom["packages"] for ref in package.get("externalRefs", [])
        if ref.get("referenceLocator", "").startswith("pkg:nuget/")
    }
    with ZipFile(zipped) as archive:
        dependencies = json.loads(archive.read("MovieApi.deps.json"))["libraries"]
    expected = {key.replace("/", "@", 1).casefold() for key, entry in dependencies.items()
                if entry["type"] == "package"}
    if not sbom["spdxVersion"].startswith("SPDX-") or not expected or expected - packages:
        raise ValueError(f"Incomplete SPDX inventory of packaged NuGet dependencies: {sorted(expected - packages)}")


def verify(bundle, out, commit, repository):
    out.mkdir(parents=True, exist_ok=False)
    with ZipFile(bundle) as archive:
        members = archive.infolist()
        if len(members) != len(FILES) + 1 or {item.filename for item in members} != FILES | {MANIFEST}:
            raise ValueError("Unexpected release archive contents")
        for item in members:
            if item.file_size > 250 * 1024 * 1024 or item.external_attr >> 28 == 0xA:
                raise ValueError(f"Invalid release entry: {item.filename}")
        archive.extractall(out)
    checksums = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    if set(checksums) != FILES or any(digest(out / name) != checksum for name, checksum in checksums.items()):
        raise ValueError("Release content checksum mismatch")
    if json.loads((out / "metadata.json").read_text(encoding="utf-8")) != {
        "format": 1, "commit": commit, "repository": repository
    }:
        raise ValueError("Release source metadata mismatch")
    for function in lambda_resources(json.loads((out / "template.json").read_text(encoding="utf-8"))):
        if function["CodeUri"] != "lambda.zip":
            raise ValueError("Template does not point exclusively to the bundled Lambda ZIP")
    validate_sbom(out / "sbom.spdx.json", out / "lambda.zip")
    return digest(bundle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    preparer = commands.add_parser("prepare")
    preparer.add_argument("template", type=Path)
    preparer.add_argument("output", type=Path)
    preparer.add_argument("--include-untracked", action="store_true")
    builder = commands.add_parser("build")
    builder.add_argument("template", type=Path)
    builder.add_argument("openapi", type=Path)
    builder.add_argument("output", type=Path)
    verifier = commands.add_parser("verify")
    verifier.add_argument("bundle", type=Path)
    verifier.add_argument("output", type=Path)
    for command in (builder, verifier):
        command.add_argument("--commit", required=True)
        command.add_argument("--repository", required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.template, args.output, args.include_untracked)
    elif not re.fullmatch(r"[a-f0-9]{40}", args.commit):
        parser.error("Expected a complete source commit SHA")
    elif args.command == "build":
        build(args.template, args.openapi, args.output, args.commit, args.repository)
    else:
        print(verify(args.bundle, args.output, args.commit, args.repository))
