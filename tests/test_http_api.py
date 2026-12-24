# -*- coding: utf-8 -*-
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import http_api


def fake_curl(body=b"{}", status=200, headers=b"", capture=None, returncode=0):
    def _run(args, **kwargs):
        if capture is not None:
            capture.append((list(args), kwargs))
        out_path = args[args.index("-o") + 1]
        hdr_path = args[args.index("-D") + 1]
        with open(out_path, "wb") as fh:
            fh.write(body)
        with open(hdr_path, "wb") as fh:
            fh.write(headers or ("HTTP/1.1 %d OK\r\n\r\n" % status).encode())
        return subprocess.CompletedProcess(
            args, returncode, stdout=str(status).encode(), stderr=b"boom" if returncode else b"")
    return _run


class HttpApiTest(unittest.TestCase):
    def test_get_params_and_json(self):
        calls = []
        with mock.patch.object(http_api.subprocess, "run",
                               fake_curl(body=b'{"a": 1}', capture=calls)):
            resp = http_api.request("GET", "https://example.test/api",
                                    params={"x": "1", "y": "два"})
        args, kwargs = calls[0]
        self.assertIn("https://example.test/api?x=1&y=%D0%B4%D0%B2%D0%B0", args)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.ok)
        self.assertEqual(resp.json(), {"a": 1})
        self.assertEqual(kwargs.get("creationflags"), getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_post_json_form_and_empty_body(self):
        calls = []
        with mock.patch.object(http_api.subprocess, "run", fake_curl(capture=calls)):
            http_api.request("POST", "https://example.test/a", json_body={"k": "v"})
            http_api.request("POST", "https://example.test/b", form={"grant_type": "refresh_token"})
            http_api.request("POST", "https://example.test/c")
            http_api.request("GET", "https://example.test/d")
        self.assertIn("Content-Type: application/json", calls[0][0])
        self.assertIn("Content-Type: application/x-www-form-urlencoded", calls[1][0])
        self.assertEqual(calls[2][0][calls[2][0].index("--data-binary") + 1], "")
        self.assertNotIn("--data-binary", calls[3][0])

    def test_multipart_file_upload(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".jpg") as img:
            img.write(b"\xff\xd8jpeg")
            img.flush()
            calls = []
            with mock.patch.object(http_api.subprocess, "run", fake_curl(capture=calls)):
                http_api.request("POST", "https://example.test/upload",
                                 files={"file": ("cover.jpg", img.name, "image/jpeg")})
        self.assertIn("-F", calls[0][0])
        field = calls[0][0][calls[0][0].index("-F") + 1]
        self.assertIn("file=@%s" % img.name, field)

    def test_retries_within_ten_second_budget(self):
        calls = []
        fake = fake_curl(status=503, capture=calls)
        with mock.patch.object(http_api.subprocess, "run", fake), \
                mock.patch.object(http_api.time, "sleep", return_value=None):
            resp = http_api.request("GET", "https://example.test/flaky", budget=10.0)
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(len(calls), 3)
        for args, _ in calls:
            timeout_val = float(args[args.index("--max-time") + 1])
            self.assertLessEqual(timeout_val, 4.0)

    def test_network_error_retries_then_raises(self):
        calls = []
        fake = fake_curl(returncode=35, capture=calls)
        with mock.patch.object(http_api.subprocess, "run", fake), \
                mock.patch.object(http_api.time, "sleep", return_value=None):
            with self.assertRaises(http_api.ApiError):
                http_api.request("GET", "https://example.test/tls")
        self.assertEqual(len(calls), 3)

    def test_no_retry_on_400_and_expired_budget(self):
        calls = []
        with mock.patch.object(http_api.subprocess, "run", fake_curl(status=400, capture=calls)):
            resp = http_api.request("GET", "https://example.test/bad")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(calls), 1)
        with mock.patch.object(http_api.subprocess, "run", fake_curl(returncode=28, capture=calls)), \
                mock.patch.object(http_api.time, "monotonic", side_effect=[0.0, 11.0, 11.1]):
            with self.assertRaises(http_api.ApiError):
                http_api.request("GET", "https://example.test/slow", budget=10.0)

    def test_set_cookie_parsing(self):
        raw = (b"HTTP/1.1 200 OK\r\n"
               b"Set-Cookie: jwt=new-token; Path=/; HttpOnly\r\n"
               b"Set-Cookie: csrftoken=abc; Path=/\r\n\r\n")
        with mock.patch.object(http_api.subprocess, "run", fake_curl(headers=raw)):
            resp = http_api.request("POST", "https://example.test/refresh")
        self.assertEqual(resp.cookies["jwt"], "new-token")
        self.assertEqual(resp.cookies["csrftoken"], "abc")


if __name__ == "__main__":
    unittest.main()
