"""SGE-owned pins, gates and publication recovery without a JVM or network."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True

SPEC = importlib.util.spec_from_file_location("sge_adapter", Path(__file__).resolve().parents[1] / "landing-adapter.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)
OLD, NEW = (letter * 40 + "-SNAPSHOT" for letter in ("a", "b"))
BASE, NEXT_BASE = "0.3.0-58-gbase-SNAPSHOT", "0.3.0-59-gnewbase-SNAPSHOT"
VERSION = "0.1.0-42-gconsumer-SNAPSHOT"
HEAD, UPSTREAM = "1" * 40, "c" * 40


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sge-adapter-")
        self.addCleanup(self.temporary.cleanup)
        self.root = (Path(self.temporary.name) / "checkout with spaces").resolve()
        (self.root / "project").mkdir(parents=True)
        (self.root / "project/plugins.sbt").write_text(
            f'libraryDependencies += "com.kubuszok" %% "balticporter-engine" % "{OLD}"\n'
            f'dependencyOverrides += "com.kubuszok" %% "balticporter-engine" % "{OLD}"\n'
            'libraryDependencies += "com.kubuszok" %% "lls-port" % { IO.read(file("Versions.scala")) }\n'
            'addSbtPlugin("com.kubuszok" % "sbt-kubuszok" % "0.2.6")\n')
        (self.root / "project/Versions.scala").write_text(f'val lls = "{BASE}"\nval unrelated = "1.2.3"\n')
        (self.root / "project/BalticPorterGen.scala").write_text("runtimeMode = balticporter.core.RuntimeMode.Vendored\n")
        for name in ("BalticPorterEcsGen.scala", "BalticPorterExtGen.scala"):
            (self.root / "project" / name).write_text("runtimeMode = balticporter.core.RuntimeMode.Dependency\n")
        (self.root / "build.sbt").write_text('val scalaVersion = "3.9.0"\n')
        (self.root / "sge-port").mkdir()
        (self.root / "sge/src/main/scala").mkdir(parents=True)
        (self.root / ".sdkmanrc").write_text("java=25.0.2-zulu\n")
        (self.root / ".jvmopts").write_text("-Xmx3g\n")
        self.saved = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.ivy = Path(self.temporary.name).resolve() / "private-ivy"
        self.calls = []
        self.fail = None
        self.old_server = False
        self.missing_artifact = False
        self.stale_lls = False
        self.wrong_marker = False
        self.missing_native = False
        self.stale_xml = False
        self.sensor_defect = None
        self.physics_defect = None
        self.generic_skip_defect = None
        self.mutate_source = False
        self.active_head = HEAD
        self.patches = [patch.object(adapter, "command", self.command), patch.object(adapter.subprocess, "run", self.fake_run)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def changed(self):
        return sorted(name for name, value in self.saved.items() if not (self.root / name).exists() or (self.root / name).read_bytes() != value)

    def untracked(self):
        return [p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()
                and "target" not in p.relative_to(self.root).parts and p.relative_to(self.root).as_posix() not in self.saved]

    def command(self, args, cwd):
        if args[1:] == ["rev-parse", "--show-toplevel"]:
            return str(self.root)
        if args[1:] == ["rev-parse", "HEAD"]:
            return self.active_head
        if args[1] == "status":
            return "\n".join(self.changed() + self.untracked())
        if args[1:4] == ["diff", "--name-only", "HEAD"]:
            return "\n".join(self.changed())
        if args[1:3] == ["ls-files", "--others"]:
            return "\n".join(self.untracked())
        if args[1:3] == ["ls-tree", "HEAD"]:
            return "160000 commit " + UPSTREAM + "\t" + args[-1]
        raise AssertionError(args)

    def request(self, **changes):
        return {"schema_version": 1, "checkout": str(self.root), "head": HEAD, "version": VERSION,
                "mode": "local", "ivy_home": str(self.ivy), "artifacts_dir": str(self.root / "target/evidence"),
                "sdkman_launcher": [sys.executable, "/fixture/sdkman.py"],
                "dependencies": {"producer": {"head": "a" * 40, "version": OLD}, "base": {"head": "d" * 40, "version": BASE}},
                "adapter_options": {"runtime_policy": "vendored-core", "dependency_nodes": {"engine": "producer", "lls": "base"}}, **changes}

    def call(self, operation, **changes):
        request = self.request(**changes)
        root, head = adapter.context(request)
        if operation == "describe":
            return adapter.describe(root)
        if operation == "repin":
            return adapter.repin(request, root)
        return getattr(adapter, operation.replace("-", "_"))(request, root, head)

    def markers(self):
        # Empty policy/provided trees have a known SHA256, independent of generator code.
        empty = "e3b0c44298fc1c14"
        core = (f"engine={OLD} base={BASE} libgdx={UPSTREAM} generator={adapter.source_hash(self.root / 'project/BalticPorterGen.scala')} "
                f"policy={empty} provided={empty} jdk=25")
        result = {"lls": core, "sge": core}
        generator = adapter.source_hash(self.root / "project/BalticPorterExtGen.scala")
        for name in ("noise", "guacamole", "anim8", "jbump", "vfx", "tools", "screens", "colorful", "ai", "regexodus", "textra", "visui"):
            suffix = f"{name}={UPSTREAM} ext-generator={generator} {name}-policy={empty}"
            if name in ("screens", "textra"):
                base = "guacamole" if name == "screens" else "regexodus"
                suffix += " " + result["sge-" + base][len(core) + 1:]
            result["sge-" + name] = core + " " + suffix
        result["sge-ecs"] = core + f" ashley={UPSTREAM} ecs-generator={adapter.source_hash(self.root / 'project/BalticPorterEcsGen.scala')} ecs-policy={empty}"
        return result

    def fake_run(self, args, stdout, stderr):
        self.assertEqual(args[2:4], ["--ivy-home", str(self.ivy)])
        self.assertEqual(args[-2], str(self.root))
        task = args[-1]
        self.calls.append(task)
        if task == "shutdown":
            self.old_server = False
            return subprocess.CompletedProcess(args, 9 if self.fail == "shutdown" else 0)
        if self.old_server:
            return subprocess.CompletedProcess(args, 8)
        if self.fail == task:
            return subprocess.CompletedProcess(args, 7)
        if task == "show sge/version":
            stdout.write("[info] " + VERSION + "\n")
        elif task == "root/publishLocal":
            self.publish()
        else:
            self.assertEqual(task, adapter.GATE_COMMAND)
            for step in task.split("; "):
                if self.fail == step:
                    return subprocess.CompletedProcess(args, 7)
                if step == "verifyLocal":
                    self.generate()
                elif step == "sge-android-smoke/testOnly sge.smoke.FirstAccelerometerSampleSuite":
                    self.sensor_report("sge-test-android-smoke", "sge.smoke.FirstAccelerometerSampleSuite", 3)
                elif step == "sge-it-android/testOnly sge.android.AndroidSensorBaselineSuite":
                    self.sensor_report("sge-it-android", "sge.android.AndroidSensorBaselineSuite", 2)
                else:
                    raise AssertionError(step)
            if self.mutate_source:
                (self.root / "build.sbt").write_text("unexpected source edit")
        return subprocess.CompletedProcess(args, 0)

    def sensor_report(self, module, name, count):
        defect = self.sensor_defect[1] if self.sensor_defect and self.sensor_defect[0] == module else None
        self.suite_report(module, name, count, defect, "TEST-Suite.xml")

    def suite_report(self, module, name, count, defect, filename):
        if defect == "missing":
            return
        xml = self.root / "target/out/jvm/scala-3.9.0" / module / "test-reports" / filename
        xml.parent.mkdir(parents=True, exist_ok=True)
        cases = 0 if defect in ("zero", "invented-count") else count - 1 if defect == "partial" else count
        skipped = cases if defect == "all-skipped" else 1 if defect == "ignored" else 0
        children = ''.join(f'<testcase name="case-{i}">{"<skipped/>" if defect == "all-skipped" or (defect in ("ignored", "undeclared-skip") and i == 0) else ""}</testcase>' for i in range(cases))
        xml.write_text(f'<testsuite name="{name}" tests="{count if defect == "invented-count" else cases}" failures="0" errors="0" skipped="{skipped}">{children}</testsuite>')
        if defect == "stale":
            import os
            os.utime(xml, (1, 1))

    def generate(self):
        target = self.root / "target"
        target.mkdir(exist_ok=True)
        (target / "local-verification").write_text(HEAD)
        for module, text in self.markers().items():
            root = target / ("balticporter-" + module)
            (root / "src_managed/main/scala").mkdir(parents=True, exist_ok=True)
            (root / "src_managed/main/scala/Fixture.scala").write_text("class Fixture {}\n")
            if self.wrong_marker:
                text = text.replace("jdk=25", "jdk=17")
            (root / ".generated-marker").write_text(text)
            if module == "sge-ecs":
                (root / ".generated-test-marker").write_text(text + " tests")
        for module, suffix in adapter.PUBLICATIONS + [("sge-jvm-platform-api", "_3"), ("sge-test-android-robolectric", "_3")]:
            axis = {"_3": "jvm", "_sjs1_3": "sjs1", "_native0.5_3": "native0.5"}[suffix]
            if (self.missing_native and axis == "native0.5") or (module == "sge-extension-physics3d" and axis == "native0.5"):
                continue
            xml = target / "out" / axis / "scala-3.9.0" / module / "test-reports/TEST-Suite.xml"
            xml.parent.mkdir(parents=True, exist_ok=True)
            defect = self.generic_skip_defect if (axis, module) == ("sjs1", "sge") else None
            skipped = 1 if defect in ("declared-skip", "invented-skip") else 0
            child = "<skipped/>" if defect in ("declared-skip", "undeclared-skip") else ""
            xml.write_text(f'<testsuite tests="2" failures="0" errors="0" skipped="{skipped}"><testcase name="a">{child}</testcase><testcase name="b"/></testsuite>')
            if self.stale_xml:
                import os
                os.utime(xml, (1, 1))

        # Keep a separate passing module suite, reproducing the loophole where all
        # native integration cases skip while a module's aggregate is still green.
        for module, name, count in (("sge-extension-physics", "sge.physics.PhysicsIntegrationSuite", 38),
                                    ("sge-extension-physics3d", "sge.physics3d.PhysicsIntegration3dSuite", 29)):
            defect = self.physics_defect[1] if self.physics_defect and self.physics_defect[0] == module else None
            self.suite_report(module, name, count, defect, "TEST-Physics.xml")

    def publish(self):
        for module, suffix in adapter.PUBLICATIONS:
            if self.missing_artifact and module == "sge-extension-visui":
                continue
            root = self.ivy / "local/com.kubuszok" / (module + suffix) / VERSION
            for name in ("ivys", "jars", "poms"):
                (root / name).mkdir(parents=True, exist_ok=True)
            (root / "ivys/ivy.xml").write_text("<ivy-module/>")
            (root / "jars" / (module + suffix + ".jar")).write_bytes(b"mock compiled jar")
            base = "stale-SNAPSHOT" if self.stale_lls else BASE
            dependency = (f"<dependencies><dependency><groupId>com.kubuszok</groupId><artifactId>lls{suffix}</artifactId><version>{base}</version></dependency></dependencies>" if module == "sge" else "")
            (root / "poms" / (module + suffix + ".pom")).write_text(f"<project><groupId>com.kubuszok</groupId><artifactId>{module}{suffix}</artifactId><version>{VERSION}</version>{dependency}</project>")

    def test_describe_actual_pins_runtime_modules_and_ci_checks(self):
        result = self.call("describe")
        self.assertEqual(result["pins"], {adapter.ENGINE: OLD, "lls": BASE})
        self.assertEqual(result["runtime"]["mode"], "vendored-core")
        self.assertEqual(len(result["publications"]), 51)
        self.assertNotIn("sge-extension-freetype_sjs1_3", {a["artifact"] for a in result["publications"]})
        self.assertIn("Android IT tests", result["required_checks"])

    def test_repin_updates_both_engine_declarations_and_separate_base_idempotently(self):
        pins = {adapter.ENGINE: NEW, "lls": NEXT_BASE}
        expected = {adapter.ENGINE: OLD, "lls": BASE}
        self.call("repin", pins=pins, expected_pins=expected)
        self.assertEqual(self.call("repin", pins=pins, expected_pins=expected)["pins"], pins)
        self.assertEqual((self.root / "project/plugins.sbt").read_text().count(NEW), 2)
        self.assertIn('"0.2.6"', (self.root / "project/plugins.sbt").read_text())
        self.assertIn('"1.2.3"', (self.root / "project/Versions.scala").read_text())

    def test_inconsistent_override_and_invented_runtime_pin_refuse(self):
        plugins = self.root / "project/plugins.sbt"
        plugins.write_text(plugins.read_text().replace('dependencyOverrides += "com.kubuszok" %% "balticporter-engine" % "' + OLD, 'dependencyOverrides += "com.kubuszok" %% "balticporter-engine" % "' + NEW))
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            self.call("describe")
        with self.assertRaises(ValueError):
            self.call("repin", pins={adapter.ENGINE: NEW, "balticporter-runtime": NEW}, expected_pins={adapter.ENGINE: OLD})

    def test_local_gate_runs_full_alias_and_censuses_all_supported_modules(self):
        result = self.call("gate")
        self.assertEqual(self.calls, ["shutdown", "verifyLocal; sge-android-smoke/testOnly sge.smoke.FirstAccelerometerSampleSuite; sge-it-android/testOnly sge.android.AndroidSensorBaselineSuite", "shutdown"])
        self.assertEqual(result["evidence"]["platforms"], ["jvm", "js", "native"])
        self.assertEqual(len(result["evidence"]["generated_sources"]["scopes"]), 15)
        self.assertEqual(result["evidence"]["test_census"]["modules"]["jvm"]["sge-test-android-robolectric"]["tests"], 2)
        modules = result["evidence"]["test_census"]["modules"]["jvm"]
        self.assertEqual(modules["sge-test-android-smoke"]["executed"], 3)
        self.assertEqual(modules["sge-it-android"]["executed"], 2)
        self.assertEqual(modules["sge-extension-physics"]["executed"], 40)
        self.assertEqual(modules["sge-extension-physics3d"]["executed"], 31)

    def test_both_sensor_suites_require_fresh_nonzero_real_case_outcomes(self):
        for module in ("sge-test-android-smoke", "sge-it-android"):
            for defect in ("missing", "zero", "ignored", "stale", "invented-count"):
                with self.subTest(module=module, defect=defect):
                    self.sensor_defect = (module, defect)
                    with self.assertRaisesRegex(ValueError, "sensor suite|XML test count"):
                        self.call("gate")

    def test_sensor_task_failure_after_verification_stamp_still_fails_gate_and_shuts_down(self):
        self.fail = "sge-it-android/testOnly sge.android.AndroidSensorBaselineSuite"
        with self.assertRaisesRegex(ValueError, "sbt failed"):
            self.call("gate")
        self.assertEqual((self.root / "target/local-verification").read_text(), HEAD)
        self.assertEqual(self.calls[-1], "shutdown")
        self.assertFalse((self.root / "target/evidence/sge-gate.json").exists())

    def test_sensor_xml_cannot_hide_skipped_case_behind_zero_summary(self):
        for module in ("sge-test-android-smoke", "sge-it-android"):
            with self.subTest(module=module):
                self.sensor_defect = (module, "undeclared-skip")
                with self.assertRaisesRegex(ValueError, "XML skipped count"):
                    self.call("gate")

    def test_both_physics_suites_require_fresh_complete_executed_outcomes(self):
        for module in ("sge-extension-physics", "sge-extension-physics3d"):
            for defect in ("missing", "zero", "partial", "ignored", "all-skipped", "stale", "invented-count"):
                with self.subTest(module=module, defect=defect):
                    self.physics_defect = (module, defect)
                    with self.assertRaisesRegex(ValueError, "physics suite|XML test count"):
                        self.call("gate")

    def test_physics_xml_cannot_hide_skipped_case_behind_zero_summary(self):
        for module in ("sge-extension-physics", "sge-extension-physics3d"):
            with self.subTest(module=module):
                self.physics_defect = (module, "undeclared-skip")
                with self.assertRaisesRegex(ValueError, "XML skipped count"):
                    self.call("gate")

    def test_every_report_checks_skip_summary_without_banning_legitimate_other_skips(self):
        for defect in ("undeclared-skip", "invented-skip"):
            with self.subTest(defect=defect):
                self.generic_skip_defect = defect
                with self.assertRaisesRegex(ValueError, "XML skipped count"):
                    self.call("gate")
        self.generic_skip_defect = "declared-skip"
        result = self.call("gate")
        row = result["evidence"]["test_census"]["modules"]["sjs1"]["sge"]
        self.assertEqual((row["tests"], row["ignored"], row["executed"]), (2, 1, 1))

    def test_old_server_wrong_ivy_is_stopped_before_central_gate(self):
        self.old_server = True
        self.call("gate", mode="central")
        self.assertEqual(self.calls, ["shutdown", adapter.GATE_COMMAND, "shutdown"])

    def test_failed_pre_start_shutdown_blocks_build(self):
        self.fail = "shutdown"
        with self.assertRaises(ValueError):
            self.call("gate")
        self.assertEqual(self.calls, ["shutdown", "shutdown"])

    def test_failed_build_still_shuts_down(self):
        self.fail = "verifyLocal"
        with self.assertRaises(ValueError):
            self.call("gate")
        self.assertEqual(self.calls[-1], "shutdown")

    def test_mutated_source_never_passes_gate(self):
        self.mutate_source = True
        with self.assertRaisesRegex(ValueError, "source changed"):
            self.call("gate")

    def test_wrong_marker_missing_native_and_stale_xml_refuse(self):
        for flag in ("wrong_marker", "missing_native", "stale_xml"):
            with self.subTest(flag=flag):
                setattr(self, flag, True)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.call("gate")
                setattr(self, flag, False)

    def test_engine_and_lls_versions_are_not_interchangeable(self):
        dependencies = self.request()["dependencies"]
        dependencies["base"]["version"] = OLD
        with self.assertRaisesRegex(ValueError, "pin differs"):
            self.call("gate", dependencies=dependencies)
        self.assertEqual(self.calls, [])

    def test_wrong_jdk_or_runtime_policy_and_dirty_source_refuse_before_start(self):
        with self.assertRaises(ValueError):
            self.call("gate", adapter_options={"runtime_policy": "align"})
        (self.root / "Other.scala").write_text("class Other {}")
        with self.assertRaises(ValueError):
            self.call("gate")
        (self.root / "Other.scala").unlink()
        (self.root / ".sdkmanrc").write_text("java=22.0.2-graalce\n")
        self.saved[".sdkmanrc"] = (self.root / ".sdkmanrc").read_bytes()
        with self.assertRaises(ValueError):
            self.call("gate")
        self.assertEqual(self.calls, [])

    def test_version_is_normal_consumer_dynver(self):
        self.assertEqual(self.call("version")["version"], VERSION)
        self.assertNotEqual(VERSION, HEAD + "-SNAPSHOT")
        self.assertEqual(self.calls, ["shutdown", "show sge/version", "shutdown"])

    def test_publication_requires_actual_version_and_all_51_coordinates(self):
        with self.assertRaises(ValueError):
            self.call("publish-local", version=NEW)
        self.assertNotIn("root/publishLocal", self.calls)
        result = self.call("publish-local")
        self.assertEqual(len(result["artifacts"]), 51)
        self.assertTrue(all(a["version"] == VERSION for a in result["artifacts"]))

    def test_published_core_cannot_link_stale_upstream_lls(self):
        self.stale_lls = True
        with self.assertRaisesRegex(ValueError, "stale upstream"):
            self.call("publish-local")

    def test_durable_receipt_reconciles_then_detects_hash_drift(self):
        result = self.call("publish-local")
        self.assertTrue(self.call("publish-local")["reconciled"])
        self.assertEqual(self.calls.count("root/publishLocal"), 1)
        Path(result["artifacts"][0]["jar"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "hash changed"):
            self.call("publish-local")

    def test_owned_partial_publication_is_preserved_before_retry(self):
        self.missing_artifact = True
        with self.assertRaises(ValueError):
            self.call("publish-local")
        original = self.ivy / "local/com.kubuszok/sge_3" / VERSION / "jars/sge_3.jar"
        original.write_bytes(b"preserved partial")
        self.missing_artifact = False
        self.call("publish-local")
        archived = list((self.ivy / "landing-archives").glob("*/sge_3/jars/sge_3.jar"))
        self.assertEqual(archived[0].read_bytes(), b"preserved partial")
        self.assertEqual(original.read_bytes(), b"mock compiled jar")

    def test_foreign_target_and_central_shadow_are_preserved_and_refused(self):
        foreign = self.ivy / "local/com.kubuszok/sge_3" / VERSION
        foreign.mkdir(parents=True)
        (foreign / "keep").write_text("foreign")
        with self.assertRaisesRegex(ValueError, "unmarked"):
            self.call("publish-local")
        self.assertEqual((foreign / "keep").read_text(), "foreign")
        (self.ivy / "local/com.kubuszok/lls-port_3" / BASE).mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "shadow"):
            self.call("gate", mode="central")

    def test_receipt_identity_change_refuses_reconciliation(self):
        receipt = self.call("publish-local")
        path = Path(receipt["publication_receipt"])
        data = json.loads(path.read_text())
        data["head"] = "f" * 40
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "identity differs"):
            self.call("publish-local")

    def test_symlinked_publication_namespace_refuses_without_moving_foreign_files(self):
        group = self.ivy / "local/com.kubuszok"
        group.parent.mkdir(parents=True)
        foreign = Path(self.temporary.name) / "foreign"
        foreign.mkdir()
        group.symlink_to(foreign, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlinks"):
            self.call("publish-local")
        self.assertEqual(list(foreign.iterdir()), [])

    def test_unexplained_compiled_tests_without_fresh_xml_refuse(self):
        classes = self.root / "target/out/jvm/scala-3.9.0/unexpected/test-classes"
        classes.mkdir(parents=True)
        (classes / "LostSuite.class").write_bytes(b"mock compiled suite")
        with self.assertRaisesRegex(ValueError, "lack fresh XML"):
            self.call("gate")


if __name__ == "__main__":
    unittest.main()
