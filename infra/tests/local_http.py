import http.client
import json
from pathlib import Path
import re
import unittest


SEED = Path(__file__).resolve().parents[1] / "local-seed.json"


class LocalHttpSmoke(unittest.TestCase):
    def request(self, method, path, status, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", 3000, timeout=60)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            payload = response.read()
            self.assertEqual(response.status, status, (method, path, payload))
            if status == 204:
                self.assertEqual(payload, b"")
                return None, response.headers
            expected_media = "application/json" if status < 400 else "application/problem+json"
            self.assertEqual(response.headers.get_content_type(), expected_media)
            data = json.loads(payload)
            if status >= 400:
                self.assertEqual(data["status"], status)
                self.assertTrue(data["traceId"])
            return data, response.headers
        finally:
            connection.close()

    def test_create_page_replace_and_delete_through_rest_gateway(self):
        for endpoint in ("/health/live", "/health/ready"):
            result, _ = self.request("GET", endpoint, 200)
            self.assertEqual(result, {"status": "Healthy"})

        payload = SEED.read_bytes()
        self.request("POST", "/movies", 415, payload, {"Content-Type": "text/plain"})
        self.request("POST", "/movies", 413, b"x" * (128 * 1024 + 1), {"Content-Type": "application/json"})
        created, headers = self.request("POST", "/movies", 201, payload, {"Content-Type": "application/json; charset=utf-8"})
        movie_id = created["movieId"]
        path, etag = headers["Location"], headers["ETag"]
        self.assertRegex(movie_id, r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
        self.assertEqual(path, f"/movies/{movie_id}")
        self.assertIsNotNone(re.fullmatch(r'"[0-9a-f]{32}"', etag))
        deleted = False
        try:
            page, _ = self.request("GET", "/movies?genre=Drama&yearMin=2024&yearMax=2024&pageSize=100", 200)
            summary = next(item for item in page["items"] if item["movieId"] == movie_id)
            self.assertNotIn("characters", summary)
            retrieved, get_headers = self.request("GET", path, 200)
            self.assertEqual(retrieved, created)
            self.assertEqual(get_headers["ETag"], etag)
            for component in ("characters", "directors"):
                result, _ = self.request("GET", f"{path}/{component}", 200)
                self.assertEqual(result, created[component])
            self.assertEqual(created["characters"][0]["actor"], created["directors"][0])

            edited = {key: created[key] for key in ("title", "year", "runtime", "rating")}
            edited.update(runtime=95, genres=[], directors=[], characters=[])
            body = json.dumps(edited)
            edit_headers = {"Content-Type": "application/json"}
            self.request("PUT", path, 428, body, edit_headers)
            self.request("PUT", path, 400, body, {**edit_headers, "If-Match": "*"})
            updated, update_headers = self.request("PUT", path, 200, body, {**edit_headers, "If-Match": etag})
            previous, etag = etag, update_headers["ETag"]
            self.assertNotEqual(etag, previous)
            self.assertEqual(updated, {**edited, "movieId": movie_id})
            self.request("DELETE", path, 412, headers={"If-Match": previous})
            self.request("DELETE", path, 204, headers={"If-Match": etag})
            deleted = True
            self.request("GET", path, 404)
        finally:
            if not deleted:
                self.request("DELETE", path, 204, headers={"If-Match": etag})


if __name__ == "__main__":
    unittest.main()
