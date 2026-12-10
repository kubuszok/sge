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

    def test_windows_only_unzip_prerequisite_precedes_unchanged_coursier_action(self):
        steps = self.setup["runs"]["steps"]
        unzip = next(i for i, step in enumerate(steps) if step.get("name") == "Ensure unzip is available (Windows)")
        coursier = next(i for i, step in enumerate(steps) if step.get("uses") == "coursier/setup-action@v3.0.2")
        self.assertLess(unzip, coursier)
        self.assertEqual(steps[unzip]["if"], "runner.os == 'Windows'")
        self.assertEqual(steps[unzip]["shell"], "pwsh")

    def test_mirror_maps_only_central_and_preserves_other_resolver_roots(self):
        path = ROOT / ".github/ci/maven-central-mirror.properties"
        entries = [line.split("=", 1) for line in path.read_text().splitlines() if line and not line.startswith("#")]
        properties = dict(entries)
        self.assertEqual(len(entries), len(properties))
        self.assertEqual(set(properties), {"central.from", "central.to", "central.type"})
        sources = set(properties["central.from"].split(";"))
        self.assertEqual(sources, {"https://repo1.maven.org/maven2", "https://repo.maven.apache.org/maven2"})
        self.assertEqual(properties["central.to"], "https://maven-central.storage-download.googleapis.com/maven2")
        self.assertEqual(properties["central.type"], "maven")
        protected = {"https://central.sonatype.com/repository/maven-snapshots", "https://maven.google.com",
                     "https://repo.scala-sbt.org/scalasbt/sbt-plugin-releases", "ivy2Local", "file:/local-repository"}
        self.assertFalse(sources & protected)

    def test_shared_setup_exports_absolute_mirror_for_root_and_nested_builds(self):
        steps = self.setup["runs"]["steps"]
        mirror = next(i for i, step in enumerate(steps) if step.get("name") == "Configure Maven Central mirror")
        coursier = next(i for i, step in enumerate(steps) if step.get("uses") == "coursier/setup-action@v3.0.2")
        self.assertLess(mirror, coursier)
        self.assertNotIn("if", steps[mirror])
        self.assertEqual(steps[coursier]["with"]["apps"], "sbt")
        workspace = self.root / "workspace with spaces"
        config = workspace / ".github/ci/maven-central-mirror.properties"
        config.parent.mkdir(parents=True)
        original = (ROOT / ".github/ci/maven-central-mirror.properties").read_bytes()
        config.write_bytes(original)
        for directory in (workspace, workspace / "sge-build", workspace / "demos"):
            with self.subTest(directory=directory.name):
                directory.mkdir(exist_ok=True)
                output = self.root / "github-env"
                output.write_text("EXISTING=preserved\n")
                env = dict(os.environ, GITHUB_WORKSPACE=str(workspace), GITHUB_ENV=str(output))
                result = subprocess.run(["bash", "-c", steps[mirror]["run"]], cwd=directory, env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(output.read_text(), f"EXISTING=preserved\nCOURSIER_MIRRORS={config}\n")
                self.assertEqual(config.read_bytes(), original)

    def test_missing_versioned_mirror_fails_before_environment_changes(self):
        step = next(step for step in self.setup["runs"]["steps"] if step.get("name") == "Configure Maven Central mirror")
        output = self.root / "github-env"
        output.write_text("EXISTING=preserved\n")
        env = dict(os.environ, GITHUB_WORKSPACE=str(self.root), GITHUB_ENV=str(output))
        result = subprocess.run(["bash", "-c", step["run"]], cwd=self.root, env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("configuration is missing", result.stdout)
        self.assertEqual(output.read_text(), "EXISTING=preserved\n")


if __name__ == "__main__":
    unittest.main()
