# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import rutube_live  # noqa: E402


def _write_session(path, jwt_value, user_agent="UA"):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"user_agent": user_agent, "captured_at": 1, "cookies": [
            {"name": "jwt", "value": jwt_value, "domain": ".rutube.ru", "path": "/"},
            {"name": "refreshToken", "value": jwt_value, "domain": ".rutube.ru", "path": "/"},
        ]}, handle)


def _resp(status=200, cookies=None, body=None):
    r = mock.Mock(status_code=status, ok=200 <= status < 400, body=b"{}")
    r.cookies = cookies or {}
    r.json.return_value = body or {}
    return r


class TestRutubeSession(unittest.TestCase):
    def _live(self, tmp, browser_recapture=True):
        path = os.path.join(tmp, "rutube-session.json")
        _write_session(path, "old")
        return rutube_live.RutubeLive(session_path=path, http=mock.Mock(),
                                      browser_recapture=browser_recapture), path

    def test_default_never_recaptures_via_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            live, _ = self._live(tmp, browser_recapture=False)
            live._http.request.return_value = _resp(403)
            live._refresh = mock.Mock(return_value=False)
            with mock.patch.object(rutube_live, "capture_session") as cap:
                for _ in range(2):
                    with self.assertRaises(rutube_live.SessionExpired):
                        live._request("GET", "v2/video/stream/x/")
            cap.assert_not_called()

    def test_multipass_refresh_updates_cookies(self):
        with tempfile.TemporaryDirectory() as tmp:
            live, path = self._live(tmp)
            live._http.request.return_value = _resp(cookies={"jwt": "refreshed"})
            self.assertTrue(live._refresh())
            self.assertEqual(live._cookies["jwt"], "refreshed")
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["cookies"][0]["value"], "refreshed")

    def test_expired_session_recaptured_and_retried_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            live, path = self._live(tmp)
            live._http.request.side_effect = [_resp(401), _resp(200)]
            live._refresh = mock.Mock(return_value=False)

            def fake_capture(session_path):
                _write_session(session_path, "new", user_agent="UA2")

            with mock.patch.object(rutube_live, "capture_session", side_effect=fake_capture) as cap:
                live._request("GET", "v2/video/stream/x/")
            cap.assert_called_once_with(path)
            self.assertEqual(live._cookies["jwt"], "new")
            self.assertEqual(live._ua, "UA2")

    def test_recapture_failure_raises_session_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            live, _ = self._live(tmp)
            live._http.request.return_value = _resp(403)
            live._refresh = mock.Mock(return_value=False)
            with mock.patch.object(rutube_live, "capture_session",
                                   side_effect=RuntimeError("нет браузера")) as cap:
                for _ in range(2):
                    with self.assertRaises(rutube_live.SessionExpired):
                        live._request("GET", "v2/video/stream/x/")
            cap.assert_called_once()

    def test_capture_attaches_tab_before_cdp(self):
        calls = []

        class FakeWb:
            @staticmethod
            def ensure_daemon():
                calls.append("daemon")

            @staticmethod
            def call(action, args=None):
                calls.append(action)
                if action == "list_browser_tabs":
                    return {"tabs": [{"tabId": 7, "url": "https://studio.rutube.ru/stream/1"}]}
                if action == "cdp":
                    return {"cookies": [
                        {"name": "refreshToken", "value": "r", "domain": ".rutube.ru"},
                        {"name": "jwt", "value": "j", "domain": ".rutube.ru"}]}
                return {}

            @staticmethod
            def evaluate(code):
                return "UA"

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"wb": FakeWb}):
            path = os.path.join(tmp, "sess.json")
            rutube_live.capture_session(path)
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
        self.assertIn("attach_tab", calls)
        self.assertLess(calls.index("attach_tab"), calls.index("cdp"))
        self.assertEqual(saved["user_agent"], "UA")


if __name__ == "__main__":
    unittest.main()
