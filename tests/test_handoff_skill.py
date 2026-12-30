"""Run the published example in separate CLI processes with isolated local stores."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "cloudmem-handoff" / "SKILL.md"


class HandoffSkillTest(unittest.TestCase):
    def test_save_resume_and_isolation(self):
        example = SKILL.read_text(encoding="utf-8").split("```sh\n")[1].split("```")[0]
        save, resume = map(shlex.split, example.splitlines())
        self.assertEqual(save[:2], ["cloudmem", "remember"])
        self.assertEqual(resume[:2], ["cloudmem", "recall"])
        self.assertIn("--local", resume)
        with tempfile.TemporaryDirectory() as tmp:
            def run(home, *args):
                output = subprocess.check_output(
                    [sys.executable, "-m", "cloudmem", "--home", str(Path(tmp) / home), *args],
                    cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1"), encoding="utf-8",
                )
                return json.loads(output)

            for home in ("local home", "other"):
                run(home, "setup")
            saved = run("local home", *save[1:])
            self.assertEqual(saved["status"], "queued")
            run("local home", "remember", "Update UI", "--topic", "Atlas", "--title", "UI")
            result = run("local home", *resume[1:])["results"]
            record = next(row for row in result if row["id"] == saved["id"])
            self.assertTrue(record["current"])
            self.assertEqual(record["topic"], "Atlas")
            self.assertEqual(record["summary"], save[2])
            self.assertEqual(run("other", *resume[1:])["results"], [])
