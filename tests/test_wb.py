# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import vk_live  # noqa: E402
import wb  # noqa: E402


class TestWbBrowser(unittest.TestCase):
    def test_ensure_browser_reuses_already_connected_extension_without_launch(self):
        with mock.patch.object(wb, "ensure_daemon") as daemon, \
                mock.patch.object(wb, "call", return_value={"tabs": []}) as call, \
                mock.patch.object(wb.subprocess, "Popen") as popen:
            self.assertTrue(wb.ensure_browser())
            daemon.assert_called_once()
            call.assert_called_once_with("list_browser_tabs")
            popen.assert_not_called()

    def test_ensure_browser_launches_configured_browser_when_extension_absent(self):
        calls = []

        def fake_call(action, args=None):
            calls.append(action)
            if len(calls) < 2:
                raise wb.WebBridgeError("extension_not_connected")
            return {"tabs": []}

        with mock.patch.object(wb, "ensure_daemon"), \
                mock.patch.object(wb, "call", side_effect=fake_call), \
                mock.patch.object(wb, "browser_command", return_value=["C:/Yandex/browser.exe"]), \
                mock.patch.object(wb.subprocess, "Popen") as popen, \
                mock.patch.object(wb.time, "sleep", return_value=None):
            self.assertTrue(wb.ensure_browser(timeout=5))
            popen.assert_called_once()
            self.assertEqual(popen.call_args[0][0], ["C:/Yandex/browser.exe"])

    def test_ensure_browser_falls_back_to_default_browser_open(self):
        with mock.patch.object(wb, "ensure_daemon"), \
                mock.patch.object(wb, "call", side_effect=wb.WebBridgeError("no ext")), \
                mock.patch.object(wb, "browser_command", return_value=None), \
                mock.patch.object(wb, "webbrowser") as webbrowser, \
                mock.patch.object(wb.time, "sleep", return_value=None), \
                mock.patch.object(wb.time, "time", side_effect=[0, 100]):
            with self.assertRaises(wb.WebBridgeError):
                wb.ensure_browser(timeout=5)
            webbrowser.open.assert_called_once_with("about:blank")

    def test_browser_command_env_overrides_config_and_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "browser.json")
            with open(cfg, "w", encoding="utf-8") as fh:
                json.dump({"command": "C:\\cfg\\browser.exe"}, fh)
            with mock.patch.object(wb, "BROWSER_CONFIG_PATH", cfg), \
                    mock.patch.dict(os.environ, {"STREAMPLANNER_BROWSER": "C:\\env\\browser.exe"}):
                self.assertEqual(wb.browser_command(), ["C:\\env\\browser.exe"])
            with mock.patch.object(wb, "BROWSER_CONFIG_PATH", cfg), \
                    mock.patch.dict(os.environ, {"STREAMPLANNER_BROWSER": ""}):
                self.assertEqual(wb.browser_command(), ["C:\\cfg\\browser.exe"])

    def test_default_browser_command_reads_user_choice_registry(self):
        fake_keys = {
            "userchoice": mock.MagicMock(),
            "command": mock.MagicMock(),
        }
        for k in fake_keys.values():
            k.__enter__ = mock.MagicMock(return_value=k)
            k.__exit__ = mock.MagicMock(return_value=False)
        with mock.patch.object(wb.winreg, "OpenKey", side_effect=[fake_keys["userchoice"], fake_keys["command"]]), \
                mock.patch.object(wb.winreg, "QueryValueEx", side_effect=[("YandexHTML", 1), ('"C:\\Yandex\\browser.exe" --single-argument %1', 1)]):
            self.assertEqual(wb._default_browser_command(), ["C:\\Yandex\\browser.exe"])

    def test_ensure_daemon_starts_binary_and_refreshes_port(self):
        states = iter([False, False, True])
        completed = mock.Mock(stdout='{"addr": "127.0.0.1:10099", "running": false}')
        with mock.patch.object(wb, "DAEMON", "http://127.0.0.1:10086/command"), \
                mock.patch.object(wb, "_daemon_http_reachable", side_effect=lambda: next(states)), \
                mock.patch.object(wb.subprocess, "run", return_value=completed) as run:
            wb.ensure_daemon()
            cmds = [c[0][0] for c in run.call_args_list]
            self.assertIn([wb.WEBBRIDGE_EXE, "status"], cmds)
            self.assertIn([wb.WEBBRIDGE_EXE, "start"], cmds)
            self.assertEqual(wb.DAEMON, "http://127.0.0.1:10099/command")


class TestCaptureUsesAnyBrowser(unittest.TestCase):
    def test_vk_capture_uses_existing_browser_tab_without_launching_browser(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"wb": mock.MagicMock()}):
            fake_wb = sys.modules["wb"]
            fake_wb.call.side_effect = lambda action, args=None: (
                {"tabs": [{"tabId": 42, "url": "https://vkvideo.ru/"}]}
                if action == "list_browser_tabs" else {"ok": True}
            )
            fake_wb.evaluate.return_value = json.dumps({"token": "tok"})
            with mock.patch.object(vk_live.time, "sleep"):
                vk_live.capture_tokens(os.path.join(tmp, "vk.json"))
            fake_wb.ensure_browser.assert_not_called()
            fake_wb.navigate.assert_not_called()
            with open(os.path.join(tmp, "vk.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["web_token"], "tok")

    def test_vk_capture_starts_browser_via_ensure_browser_when_not_connected(self):
        events = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"wb": mock.MagicMock()}):
            fake_wb = sys.modules["wb"]
            fake_wb.ensure_browser.side_effect = lambda: events.append("ensure_browser")
            fake_wb.navigate.side_effect = lambda *a, **kw: events.append("navigate")

            def fake_call(action, args=None):
                events.append(action)
                if action == "list_browser_tabs":
                    raise RuntimeError("extension_not_connected")
                return {}

            fake_wb.call.side_effect = fake_call
            fake_wb.evaluate.return_value = json.dumps({"token": "tok2"})
            with mock.patch.object(vk_live.time, "sleep"):
                vk_live.capture_tokens(os.path.join(tmp, "vk.json"))
            self.assertIn("ensure_browser", events)
            self.assertLess(events.index("ensure_browser"), events.index("navigate"))
            with open(os.path.join(tmp, "vk.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["web_token"], "tok2")


if __name__ == "__main__":
    unittest.main()
