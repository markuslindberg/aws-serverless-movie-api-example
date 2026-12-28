import argparse
import json
import os
import re
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4


MOVIE_ID = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")
ETAG = re.compile(r'"[^"\\,\x00-\x20\x7f]+"')


def call(endpoint, region, method, path, body=None, etag=None, signed=True):
    args = ["curl", "--disable", "--silent", "--show-error", "--include", "--suppress-connect-headers",
            "--connect-timeout", "10", "--max-time", "25", "--proto", "=https",
            "--request", method, "--header", "Expect:", "--header", "Accept: application/json", endpoint + path]
    config = ""
    if signed:
        credentials = f"{os.environ['AWS_ACCESS_KEY_ID']}:{os.environ['AWS_SECRET_ACCESS_KEY']}"
        token = os.environ["AWS_SESSION_TOKEN"]
        config = f"user = {json.dumps(credentials)}\nheader = {json.dumps('x-amz-security-token: ' + token)}\n"
        args += ["--config", "-", "--aws-sigv4", f"aws:amz:{region}:execute-api"]
    if body is not None:
        args += ["--header", "Content-Type: application/json", "--data-binary", json.dumps(body)]
    if etag is not None:
        args += ["--header", "If-Match: " + etag]
    response = subprocess.run(args, input=config.encode(), capture_output=True, check=True).stdout
    header, separator, payload = response.partition(b"\r\n\r\n")
    if not separator:
        raise ValueError(f"{method} {path}: malformed HTTP response")
    status, *lines = header.decode("iso-8859-1").split("\r\n")
    headers = dict((line.partition(":")[0].lower(), line.partition(":")[2].strip()) for line in lines)
    return int(status.split()[1]), headers, payload


def expect(response, status, operation):
    if response[0] != status:
        raise ValueError(f"{operation}: expected HTTP {status}, got {response[0]}")
    return response[1], response[2]


def tag(headers):
    value = headers.get("etag", "")
    if not ETAG.fullmatch(value):
        raise ValueError("Missing or invalid strong ETag")
    return value


def promote_smoke(stage, endpoint, region):
    host = urlsplit(endpoint)
    if not re.fullmatch(r"[a-z0-9]{10}\.execute-api\." + re.escape(region) + r"\.amazonaws\.com", host.netloc) \
            or host.scheme != "https" or host.path != f"/{stage}" or host.query or host.fragment:
        raise ValueError("Endpoint is not the expected stage and region")

    def request(method, path, **kwargs):
        if stage == "prod" and method != "GET":
            raise ValueError("Production smoke is read-only")
        return call(endpoint, region, method, path, **kwargs)

    expect(request("GET", "/health/live", signed=False), 403, "unsigned health")
    for path in ("/health/live", "/health/ready"):
        _, payload = expect(request("GET", path), 200, path)
        if not isinstance(json.loads(payload).get("status"), str):
            raise ValueError(f"{path}: missing health status")
    _, payload = expect(request("GET", "/movies?pageSize=1"), 200, "list")
    if not isinstance(json.loads(payload).get("items"), list):
        raise ValueError("List response does not contain an items array")
    if stage == "prod":
        print("Production smoke passed: unsigned request denied, signed live/ready/list succeeded.")
        return

    title = f"CI smoke {uuid4().hex}"
    movie = {"title": title, "year": 2026, "runtime": 82, "rating": 6.5,
             "genres": [], "directors": [], "characters": []}
    path = None
    deleted = False
    try:
        headers, payload = expect(request("POST", "/movies", body=movie), 201, "create")
        movie_id = json.loads(payload)["movieId"]
        if not MOVIE_ID.fullmatch(movie_id):
            raise ValueError("Create did not return a canonical movie ID")
        path = f"/movies/{movie_id}"
        print(f"Created dev fixture {movie_id}")
        location = urlsplit(headers.get("location", ""))
        if location.path not in {path, f"/{stage}{path}"} or location.netloc not in {"", host.netloc}:
            raise ValueError("Create Location does not identify the fixture")
        before = tag(headers)
        headers, payload = expect(request("GET", path), 200, "detail")
        if tag(headers) != before or json.loads(payload)["title"] != title:
            raise ValueError("Create and detail disagree")
        for relation in ("characters", "directors"):
            _, payload = expect(request("GET", f"{path}/{relation}"), 200, relation)
            if json.loads(payload) != []:
                raise ValueError(f"Unexpected {relation} on isolated empty fixture")
        expect(request("PUT", path, body=movie), 428, "missing If-Match")
        replacement = {**movie, "title": title + " revised"}
        headers, payload = expect(request("PUT", path, body=replacement, etag=before), 200, "replace")
        current = tag(headers)
        if current == before or json.loads(payload)["title"] != replacement["title"]:
            raise ValueError("Replace did not persist the new title and version")
        expect(request("DELETE", path, etag=before), 412, "stale delete")
        _, payload = expect(request("DELETE", path, etag=current), 204, "delete")
        deleted = True
        if payload:
            raise ValueError("DELETE 204 returned a body")
        expect(request("GET", path), 404, "deleted detail")
    finally:
        if path and not deleted:
            response = request("GET", path)
            if response[0] != 404:
                headers, _ = expect(response, 200, "cleanup detail")
                expect(request("DELETE", path, etag=tag(headers)), 204, f"cleanup fixture {path}")
    print("Dev smoke passed: signed read/write/health contracts and conditional cleanup.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("dev", "prod"))
    parser.add_argument("endpoint")
    parser.add_argument("region")
    args = parser.parse_args()
    promote_smoke(args.stage, args.endpoint, args.region)
