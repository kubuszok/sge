#!/usr/bin/env python3
"""Exercise the CI retry boundary with fake commands, sleep and cache cleanup."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FAKE = '''import pathlib, sys
mode, counter = sys.argv[1], pathlib.Path(sys.argv[2])
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
if mode == "permanent-download" or (attempt == 1 and mode != "success"):
    if mode != "format":
        print("[error] java.io.EOFException: Premature EOF downloading snapshot.jar")
    if mode in ("format", "mixed-format"):
        print("[error] scalafmt: 1 files must be formatted")
    elif mode == "compile":
        print("[error] -- [E006] Not Found Error: /fixture/build.sbt:1:0")
    elif mode == "test":
        print("==> X failed test")
    elif mode == "success-with-failed-test":
        print("==> X failed test")
        sys.exit(0)
    sys.exit(42)
print("[success] Total time: 1 s")
'''


class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        paths = [ROOT / ".github/actions" / name / "action.yml" for name in ("sbt-guarded", "check-format", "setup-scala")]
        # Ruby's standard YAML parser avoids a test-only Python package dependency.
        cls.guard, cls.format, cls.setup = json.loads(subprocess.check_output(
            ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(ARGV.map { |p| YAML.load_file(p) })", *map(str, paths)], text=True))
        cls.script = cls.guard["runs"]["steps"][0]["run"]

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sge-ci-guard-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.fake = self.root / "fake-command.py"
        self.fake.write_text(FAKE)
        self.counter = self.root / "attempts"
        for name in ("sleep", "find"):
            path = self.bin / name
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$MOCK_' + name.upper() + '_LOG"\n')
            path.chmod(0o755)

    def run_guard(self, mode, require=""):
        env = dict(os.environ)
        env.update(PATH=str(self.bin) + os.pathsep + env["PATH"], RUNNER_TEMP=str(self.root), RUNNER_OS="Linux",
                   GUARDED_COMMAND=shlex.join([sys.executable, str(self.fake), mode, str(self.counter)]),
                   GUARDED_REQUIRE=require, GUARDED_SENTINEL="", MOCK_SLEEP_LOG=str(self.root / "sleeps"), MOCK_FIND_LOG=str(self.root / "finds"))
        result = subprocess.run(["bash", "-c", self.script], cwd=self.root, env=env, text=True, capture_output=True)
        return result, int(self.counter.read_text())

    def test_truncated_snapshot_download_retries_then_succeeds(self):
        result, attempts = self.run_guard("download")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(attempts, 2)
        self.assertEqual((self.root / "sleeps").read_text(), "30\n")

    def test_permanent_download_failure_remains_failed_after_three_attempts(self):
        result, attempts = self.run_guard("permanent-download")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 3)
        self.assertEqual((self.root / "sleeps").read_text(), "30\n60\n")

    def test_real_format_failure_is_final(self):
        result, attempts = self.run_guard("format")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)
        self.assertFalse((self.root / "sleeps").exists())

    def test_format_failure_with_earlier_download_message_never_retries_to_green(self):
        result, attempts = self.run_guard("mixed-format")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)
        self.assertIn("must be formatted", (self.root / "sbt-guarded.log").read_text())

    def test_compile_failure_with_earlier_download_message_is_final(self):
        result, attempts = self.run_guard("compile")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)

    def test_test_failure_with_earlier_download_message_is_final(self):
        result, attempts = self.run_guard("test")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)

    def test_failed_test_marker_cannot_hide_behind_exit_zero(self):
        result, attempts = self.run_guard("success-with-failed-test")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)

    def test_completion_requirement_still_applies_to_test_callers(self):
        result, attempts = self.run_guard("success", require="not-present")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)

    def test_format_actions_preserve_command_and_separate_build_directory(self):
        root, plugin = self.format["runs"]["steps"][:2]
        for step in (root, plugin):
            self.assertEqual(step["uses"], "./.github/actions/sbt-guarded")
            self.assertEqual(step["with"]["command"], 'sbt "scalafmtCheckAll; scalafmtSbtCheck"')
            self.assertEqual(step["with"]["require"], "")
        self.assertEqual(plugin["with"]["working-directory"], "sge-build")

    def test_windows_only_unzip_prerequisite_precedes_coursier_setup(self):
        steps = self.setup["runs"]["steps"]
        unzip = next(i for i, step in enumerate(steps) if step.get("name") == "Ensure unzip is available (Windows)")
        coursier = next(i for i, step in enumerate(steps) if step.get("uses") == "kubuszok/github-actions/setup-scala@main")
        self.assertLess(unzip, coursier)
        self.assertEqual(steps[unzip]["if"], "runner.os == 'Windows'")
        self.assertEqual(steps[unzip]["shell"], "pwsh")

    def test_shared_setup_installs_sbt_from_maven_central_mirror_first(self):
        steps = self.setup["runs"]["steps"]
        setup = [i for i, step in enumerate(steps) if step.get("uses") == "kubuszok/github-actions/setup-scala@main"]
        self.assertEqual(len(setup), 1)
        step = steps[setup[0]]
        self.assertNotIn("if", step)
        self.assertEqual(step["with"]["apps"], "sbt")
        # Only the snapshot directory is cached, by the step above; no general coursier cache.
        self.assertEqual(step["with"]["cache"], False)
        unzip = next(i for i, s in enumerate(steps) if s.get("name") == "Ensure unzip is available (Windows)")
        self.assertLess(unzip, setup[0])
        # coursier is installed only through the shared step, which configures the mirror first.
        self.assertFalse(any(str(s.get("uses", "")).startswith("coursier/setup-action") for s in steps))
        # The mirror is a first choice with repo1 as fallback, not a replacement of Central.
        self.assertFalse(any("COURSIER_MIRRORS" in (s.get("run") or "") for s in steps))
        self.assertFalse((ROOT / ".github/ci/maven-central-mirror.properties").exists())


if __name__ == "__main__":
    unittest.main()
