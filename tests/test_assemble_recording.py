# -*- coding: utf-8 -*-
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)

import assemble_recording as ar  # noqa: E402


class TestAssembleRecording(unittest.TestCase):
    def test_find_segments_skips_recent_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = 10000.0
            for name, age in [("old.mkv", 3600), ("recent.mkv", 5), ("итог.mkv", 3600), ("note.txt", 3600)]:
                path = os.path.join(tmp, name)
                with open(path, "wb"): pass
                os.utime(path, (now - age, now - age))
            out = os.path.join(tmp, "итог.mkv")
            found = ar.find_segments(tmp, now=now, exclude=out)
            self.assertEqual([os.path.basename(p) for p in found], ["old.mkv"])
            found_active = ar.find_segments(tmp, include_active=True, now=now, exclude=out)
            self.assertEqual(len(found_active), 2)

    def test_concat_refuses_overwrite_without_flag_and_maps_optional_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            seg = os.path.join(tmp, "part.mkv")
            out = os.path.join(tmp, "итог.mkv")
            with open(seg, "wb"): pass
            open(out, "wb").write(b"existing")
            with self.assertRaises(FileExistsError):
                ar.concat_segments("ffmpeg", [seg], out)
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                open(out, "wb").write(b"new")
                return mock.Mock(returncode=0, stderr="")

            with mock.patch.object(ar.subprocess, "run", fake_run):
                ar.concat_segments("ffmpeg", [seg], out, overwrite=True)
            self.assertIn("0:a?", calls[0])


if __name__ == "__main__":
    unittest.main()
