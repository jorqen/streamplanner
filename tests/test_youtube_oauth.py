# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from youtube_oauth import YouTubeOAuth  # noqa: E402


def _resp(status=200, body=None, text=""):
    r = mock.Mock(status_code=status, text=text or json.dumps(body or {}))
    r.ok = 200 <= status < 400
    r.json.return_value = body or {}
    return r


class TestYouTubeOAuth(unittest.TestCase):
    def _files(self, tmp, client_extra=None):
        client_path = os.path.join(tmp, "client.json")
        token_path = os.path.join(tmp, "token.json")
        client = {"client_id": "id", "client_secret": "secret",
                  "token_uri": "https://oauth2.googleapis.com/token",
                  "auth_uri": "https://accounts.google.com/o/oauth2/auth"}
        client.update(client_extra or {})
        with open(client_path, "w", encoding="utf-8") as handle:
            json.dump({"installed": client}, handle)
        with open(token_path, "w", encoding="utf-8") as handle:
            json.dump({"refresh_token": "refresh"}, handle)
        return client_path, token_path

    def test_refresh_uses_local_files_without_leaking_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path, token_path = self._files(tmp)
            http = mock.Mock()
            http.request.return_value = _resp(body={"access_token": "access", "expires_in": 3600})
            oauth = YouTubeOAuth(client_path, token_path, http=http)
            self.assertEqual(oauth.access_token(), "access")
            with open(token_path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["refresh_token"], "refresh")
            self.assertNotIn("client_secret", json.dumps(saved))

    def test_invalid_grant_default_does_not_reauthenticate_in_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path, token_path = self._files(tmp)
            http = mock.Mock()
            http.request.return_value = _resp(400, text='{"error": "invalid_grant"}')
            oauth = YouTubeOAuth(client_path, token_path, http=http)
            with mock.patch.object(oauth, "authenticate") as auth, \
                    mock.patch("youtube_oauth.webbrowser") as wb_mod:
                with self.assertRaises(RuntimeError):
                    oauth.access_token()
            auth.assert_not_called()
            wb_mod.open.assert_not_called()

    def test_invalid_grant_triggers_reauthentication_once_when_allowed(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            client_path, token_path = self._files(tmp)
            http = mock.Mock()
            http.request.return_value = _resp(400, text='{"error": "invalid_grant"}')
            oauth = YouTubeOAuth(client_path, token_path, http=http, allow_browser_reauth=True)

            def fake_auth():
                with open(token_path, "w", encoding="utf-8") as handle:
                    json.dump({"access_token": "fresh", "refresh_token": "r2",
                               "expires_at": time.time() + 3600}, handle)

            with mock.patch.object(oauth, "authenticate", side_effect=fake_auth) as auth:
                self.assertEqual(oauth.access_token(), "fresh")
            auth.assert_called_once()

    def test_failed_reauth_raises_and_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path, token_path = self._files(tmp)
            http = mock.Mock()
            http.request.return_value = _resp(400, text='{"error": "invalid_grant"}')
            oauth = YouTubeOAuth(client_path, token_path, http=http, allow_browser_reauth=True)
            with mock.patch.object(oauth, "authenticate",
                                   side_effect=RuntimeError("нет браузера")) as auth:
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        oauth.access_token()
            auth.assert_called_once()

    def test_wrong_channel_rejected_after_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path, token_path = self._files(tmp, {"channel_id": "UC-expected"})
            http = mock.Mock()
            http.request.return_value = _resp(body={"items": [{"id": "UC-other"}]})
            oauth = YouTubeOAuth(client_path, token_path, http=http)
            with self.assertRaises(RuntimeError):
                oauth._verify_channel(oauth._client(), "access")
            http.request.return_value = _resp(body={"items": [{"id": "UC-expected"}]})
            oauth._verify_channel(oauth._client(), "access")


if __name__ == "__main__":
    unittest.main()
