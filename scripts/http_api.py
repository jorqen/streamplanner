# -*- coding: utf-8 -*-
"""Минимальный HTTP-клиент поверх curl (Windows Schannel).

Обход DPI-сбросов TLS Python/OpenSSL к Google и единые быстрые ретраи:
весь запрос вместе с повторами укладывается в budget секунд (по умолчанию 10).
"""
import json
import os
import subprocess
import tempfile
import time
import urllib.parse

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RETRY_STATUSES = {502, 503, 504}


class ApiError(RuntimeError):
    pass


class HttpResponse:
    def __init__(self, status_code, headers, body):
        self.status_code = status_code
        self.headers = headers
        self.body = body

    @property
    def ok(self):
        return 200 <= self.status_code < 300

    @property
    def text(self):
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)

    @property
    def cookies(self):
        cookies = {}
        for name, value in self.headers:
            if name.lower() == "set-cookie":
                pair = value.split(";", 1)[0].strip()
                if "=" in pair:
                    key, val = pair.split("=", 1)
                    cookies[key.strip()] = val.strip()
        return cookies


def _parse_headers(raw):
    last = raw.decode("iso-8859-1").replace("\r\n", "\n").split("\n\n")
    block = next((part for part in reversed(last) if "HTTP/" in part), last[-1] if last else "")
    result = []
    for line in block.splitlines()[1:]:
        if ":" in line:
            key, val = line.split(":", 1)
            result.append((key.strip(), val.strip()))
    return result


def _run_curl(method, url, params, json_body, form, headers, files, raw_path, timeout):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    out_fd, out_path = tempfile.mkstemp(prefix="sp-http-out-")
    hdr_fd, hdr_path = tempfile.mkstemp(prefix="sp-http-hdr-")
    os.close(out_fd)
    os.close(hdr_fd)
    body_path = None
    try:
        args = ["curl", "-sS", "-X", method.upper(), "-o", out_path, "-D", hdr_path,
                "-w", "%{http_code}", "--max-time", "%.1f" % max(0.5, timeout)]
        for name, value in (headers or {}).items():
            args += ["-H", "%s: %s" % (name, value)]
        if raw_path:
            args += ["--data-binary", "@" + raw_path]
        payload = None
        if files and not raw_path:
            for name, (filename, path, mimetype) in files.items():
                args += ["-F", "%s=@%s;type=%s;filename=%s" % (name, path, mimetype, filename)]
        elif json_body is not None:
            payload = json.dumps(json_body).encode("utf-8")
            args += ["-H", "Content-Type: application/json"]
        elif form is not None:
            payload = urllib.parse.urlencode(form).encode("utf-8")
            args += ["-H", "Content-Type: application/x-www-form-urlencoded"]
        if payload is not None:
            body_fd, body_path = tempfile.mkstemp(prefix="sp-http-body-")
            with os.fdopen(body_fd, "wb") as fh:
                fh.write(payload)
            args += ["--data-binary", "@" + body_path]
        elif not raw_path and not files and method.upper() not in ("GET", "HEAD"):
            args += ["--data-binary", ""]
        args.append(url)
        proc = subprocess.run(args, capture_output=True, timeout=timeout + 2,
                              creationflags=_NO_WINDOW)
        if proc.returncode != 0:
            raise ApiError("curl: код %d (%s)" % (
                proc.returncode, proc.stderr.decode("utf-8", errors="replace")[:120]))
        try:
            status = int(proc.stdout.decode("ascii", errors="replace").strip())
        except ValueError as exc:
            raise ApiError("curl: некорректный HTTP-статус") from exc
        with open(out_path, "rb") as fh:
            body = fh.read()
        with open(hdr_path, "rb") as fh:
            hdrs = _parse_headers(fh.read())
        return HttpResponse(status, hdrs, body)
    finally:
        for path in (out_path, hdr_path, body_path):
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass


def request(method, url, *, params=None, json_body=None, form=None, headers=None,
            files=None, raw_path=None, budget=10.0, retries=2):
    deadline = time.monotonic() + budget
    attempt = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ApiError("HTTP: превышен лимит %.0f с (%s %s)" % (budget, method, url))
        timeout = min(4.0, remaining)
        try:
            resp = _run_curl(method, url, params, json_body, form, headers, files, raw_path, timeout)
            if resp.status_code not in RETRY_STATUSES or attempt >= retries:
                return resp
        except (ApiError, subprocess.TimeoutExpired) as exc:
            if attempt >= retries or time.monotonic() >= deadline:
                raise ApiError("HTTP %s %s: %s" % (method, url, exc)) from exc
        attempt += 1
        pause = min(0.8 * attempt, deadline - time.monotonic())
        if pause > 0:
            time.sleep(pause)
