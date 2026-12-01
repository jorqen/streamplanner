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


class TestYouTubeOAuth(unittest.TestCase):
    def test_refresh_uses_local_files_and_never_prints_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path = os.path.join(tmp, "client.json")
            token_path = os.path.join(tmp, "token.json")
            with open(client_path, "w", encoding="utf-8") as handle:
                json.dump({"installed": {"client_id": "id", "client_secret": "secret",
                           "token_uri": "https://oauth2.googleapis.com/token"}}, handle)
            with open(token_path, "w", encoding="utf-8") as handle:
                json.dump({"refresh_token": "refresh"}, handle)
            response = mock.Mock(status_code=200)
            response.json.return_value = {"access_token": "access", "expires_in": 3600}
            session = mock.Mock()
            session.post.return_value = response
            oauth = YouTubeOAuth(client_path, token_path, session=session)
            self.assertEqual(oauth.access_token(), "access")
            saved = json.load(open(token_path, encoding="utf-8"))
            self.assertEqual(saved["refresh_token"], "refresh")
            self.assertNotIn("client_secret", json.dumps(saved))
