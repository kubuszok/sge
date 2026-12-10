#!/usr/bin/env python3
"""SGE-owned landing operations: one operation argv, JSON stdin/stdout, diagnostics stderr."""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

SCHEMA = 1
ENGINE = "balticporter-engine"
PIN_FILES = {ENGINE: "project/plugins.sbt", "lls": "project/Versions.scala"}
EXTENSIONS = ("ai", "anim8", "colorful", "controllers", "ecs", "freetype", "gltf", "graphs", "jbump", "noise", "physics", "physics3d", "screens", "textra", "tools", "vfx", "visui")
PUBLICATIONS = [("sge", suffix) for suffix in ("_3", "_sjs1_3", "_native0.5_3")] + [
    ("sge-extension-" + module, suffix) for module in EXTENSIONS
    for suffix in (("_3", "_native0.5_3") if module == "freetype" else ("_3",) if module == "tools" else ("_3", "_sjs1_3", "_native0.5_3"))]
PLATFORMS = ("linux-x86_64", "linux-aarch64", "macos-aarch64", "windows-x86_64")
CHECKS = (["Plan matrix", "Scalafmt check", "re-scale enforce", "sge-build scripted tests", "Generate port (Baltic Porter)", "Scaladoc (published modules)"]
          + [f"Compile ({p})" for p in ("jvm", "js", "native")]
          + [f"JVM tests ({p})" for p in PLATFORMS]
          + ["Scala.js tests"] + [f"Scala Native tests ({p})" for p in PLATFORMS]
          + [f"Native FFI IT tests ({p})" for p in PLATFORMS]
          + ["Native runtime (linux-x86_64)", "Gauntlet (headless probes)", "Desktop IT tests", "JVM Platform IT tests", "Android IT tests"])
VERSION_COMMAND = "show sge/version"
PUBLISH_COMMAND = "root/publishLocal"
SENSOR_SUITES = (
    ("sge-test-android-smoke", "sge.smoke.FirstAccelerometerSampleSuite", 3),
    ("sge-it-android", "sge.android.AndroidSensorBaselineSuite", 2),
)
PHYSICS_SUITES = (
    ("sge-extension-physics", "sge.physics.PhysicsIntegrationSuite", 38),
    ("sge-extension-physics3d", "sge.physics3d.PhysicsIntegration3dSuite", 29),
)
GATE_COMMAND = ("verifyLocal; sge-android-smoke/testOnly sge.smoke.FirstAccelerometerSampleSuite; "
                "sge-it-android/testOnly sge.android.AndroidSensorBaselineSuite")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(argv, cwd):
    return subprocess.check_output(argv, cwd=cwd, text=True).strip()


def absolute(value, label):
    require(isinstance(value, str) and Path(value).is_absolute(), f"{label} must be an absolute path")
    return Path(value).resolve()


def context(request):
    require(request.get("schema_version") == SCHEMA, "unsupported schema_version")
    checkout = absolute(request.get("checkout"), "checkout")
    require(command(["git", "rev-parse", "--show-toplevel"], checkout) == str(checkout), "checkout must be repository root")
    head = command(["git", "rev-parse", "HEAD"], checkout)
    require(request.get("head") == head, "captured head differs from checkout HEAD")
    return checkout, head


def dirty(checkout):
    return command(["git", "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"], checkout)


def pin_data(checkout):
    require(all((checkout / name).resolve().is_relative_to(checkout) and not (checkout / name).is_symlink()
                for name in set(PIN_FILES.values())), "pin files must stay inside checkout without symlinks")
    texts = {name: (checkout / name).read_text() for name in set(PIN_FILES.values())}
    require(re.search(r'"lls-port"\s*%\s*\{', texts["project/plugins.sbt"]) and "Versions.scala" in texts["project/plugins.sbt"], "lls-port must follow the independent Versions.lls pin dynamically")
    matches, pins = {}, {}
    for artifact, filename in PIN_FILES.items():
        prefix = r'^\s*(?:libraryDependencies|dependencyOverrides)\s*\+=\s*'
        pattern = (r'^\s*val\s+lls\s*=\s*"([^"\n]+)"' if artifact == "lls" else
                   prefix + r'"com\.kubuszok"\s*%%\s*"' + artifact + r'"\s*%\s*"([^"\n]+)"')
        found = list(re.finditer(pattern, texts[filename], re.MULTILINE))
        require(len(found) == (2 if artifact == ENGINE else 1), f"expected explicit unambiguous declarations for {artifact}")
        require(len({m.group(1) for m in found}) == 1, f"inconsistent declarations for {artifact}")
        matches[artifact] = found
        pins[artifact] = found[0].group(1)
    return texts, matches, pins


def describe(checkout):
    pins = pin_data(checkout)[2]
    return {"pins": pins, "pin_paths": sorted(set(PIN_FILES.values())), "required_checks": CHECKS,
            "version_lock_satisfied": True,
            "dependency_pin_groups": {"engine": [ENGINE], "lls": ["lls"]},
            "runtime": {"mode": "vendored-core", "external_pin": None, "extensions": "read core support types"},
            "publications": [{"group": "com.kubuszok", "artifact": module + suffix} for module, suffix in PUBLICATIONS],
            "toolchain": {"java": "25.0.2-zulu", "pin_path": ".sdkmanrc"},
            "workflows": [{"path": ".github/workflows/ci.yml", "name": "CI", "events": ["pull_request", "push"]},
                          {"path": ".github/workflows/release.yml", "name": "Sonatype Release", "events": ["push", "pull_request"], "required_checks": ["Validate release commit", "Publish Snapshot"]}]}


def runtime_policy(request):
    require(request.get("adapter_options", {}).get("runtime_policy") == "vendored-core", "explicit runtime_policy=vendored-core required")


def repin(request, checkout):
    runtime_policy(request)
    texts, matches, actual = pin_data(checkout)
    target, expected = request.get("pins"), request.get("expected_pins")
    require(isinstance(target, dict) and set(target) == set(PIN_FILES), "pins must name engine and separate lls dependency; core runtime is vendored")
    require(isinstance(expected, dict) and set(expected) == set(PIN_FILES), "expected_pins must name all owned pins")
    require(all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]*", v) for v in target.values()), "invalid version")
    # A retry may observe the complete pending repin, but must never absorb unrelated edits.
    status = dirty(checkout)
    if actual == target:
        changed = command(["git", "diff", "--name-only", "HEAD"], checkout).splitlines()
        require(set(changed) <= set(texts), "unrelated changes during repin retry")
        require(not command(["git", "ls-files", "--others", "--exclude-standard"], checkout), "untracked source during repin retry")
        return {"pins": actual, "changed_paths": sorted(changed)}
    require(not status, "repin requires a clean checkout")
    require(actual == expected, "expected_pins differ from current declarations")
    replacements = collections.defaultdict(list)
    for artifact, found in matches.items():
        if actual[artifact] != target[artifact]:
            replacements[PIN_FILES[artifact]].extend((m.start(1), m.end(1), target[artifact]) for m in found)
    require(all(not (checkout / name).is_symlink() for name in texts), "pin file may not be a symlink")
    for filename, edits in replacements.items():
        text = texts[filename]
        for start, end, value in sorted(edits, reverse=True):
            text = text[:start] + value + text[end:]
        path = checkout / filename
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
            output.write(text)
            temp = Path(output.name)
        temp.chmod(path.stat().st_mode)
        os.replace(temp, path)
    return {"pins": pin_data(checkout)[2], "changed_paths": sorted(replacements)}


def toolchain(request, checkout):
    pin = checkout / ".sdkmanrc"
    require(all(not (checkout / name).is_symlink() and (checkout / name).resolve().is_relative_to(checkout)
                for name in (".sdkmanrc", ".jvmopts")), "build options must be checkout-owned regular files")
    entries = [line.split("#", 1)[0].strip() for line in pin.read_text().splitlines()]
    require([line for line in entries if line] == ["java=25.0.2-zulu"], "SGE requires SDKMAN java=25.0.2-zulu")
    launcher = request.get("sdkman_launcher")
    require(isinstance(launcher, list) and launcher and all(isinstance(a, str) and a for a in launcher), "sdkman_launcher must be trusted argv prefix")
    require(Path(launcher[0]).is_absolute(), "SDKMAN launcher executable must be absolute")
    ivy = absolute(request.get("ivy_home"), "ivy_home")
    default = (Path.home() / ".ivy2").resolve()
    require(ivy != default and default not in ivy.parents and ivy not in default.parents, "build requires an isolated Ivy home")
    require(not any(c.isspace() or c in "\"'\\" for c in str(ivy)), "Ivy home cannot contain whitespace, quotes or backslashes")
    options = (checkout / ".jvmopts").read_text().splitlines()
    require(not any("sbt.override.build.repos" in o or "sbt.repository.config" in o or "maven.repo.local" in o for o in options), "repository overrides require separate audited configuration")
    configured = [o.split("=", 1)[1] for o in options if o.startswith("-Dsbt.ivy.home=")]
    require(not configured, "SDKMAN --ivy-home cannot be combined with a source Ivy property")
    require((ivy / "local").resolve().is_relative_to(ivy), "Ivy local directory escapes isolated home")
    return launcher + ["--ivy-home", str(ivy)], ivy


def build_inputs(request, checkout):
    require(not dirty(checkout), "build requires a clean committed checkout, including untracked source")
    runtime_policy(request)
    pins = pin_data(checkout)[2]
    core = (checkout / "project/BalticPorterGen.scala").read_text()
    require("runtimeMode = balticporter.core.RuntimeMode.Vendored" in core, "core runtime vendoring contract changed")
    for name in ("BalticPorterEcsGen.scala", "BalticPorterExtGen.scala"):
        require("balticporter.core.RuntimeMode.Dependency" in (checkout / "project" / name).read_text(), "extension runtime contract changed")
    require(not re.search(r'"com\.kubuszok"\s*%%\s*"balticporter-runtime"', (checkout / "build.sbt").read_text()), "external runtime pin conflicts with vendored-core policy")
    dependencies = request.get("dependencies", {})
    require(isinstance(dependencies, dict) and dependencies, "captured dependency identities required")
    bindings = request.get("adapter_options", {}).get("dependency_nodes", {})
    require(isinstance(bindings, dict) and set(bindings) == {"engine", "lls"}, "explicit engine/lls dependency_nodes mapping required")
    require(all(isinstance(node, str) and node in dependencies for node in bindings.values()), "mapped dependency node is missing")
    require(len(set(bindings.values())) == 2, "engine and upstream-consumer dependencies must be distinct nodes")
    for role, node in bindings.items():
        dependency = dependencies[node]
        require(isinstance(dependency, dict) and re.fullmatch(r"[0-9a-f]{40}", dependency.get("head", "")), "invalid dependency head")
        require(isinstance(dependency.get("version"), str), "invalid dependency version")
        require(pins[ENGINE if role == "engine" else "lls"] == dependency["version"], "engine or upstream-consumer pin differs from mapped dependency version")
    launcher, ivy = toolchain(request, checkout)
    mode = request.get("mode")
    require(mode in ("local", "central"), "mode must be local or central")
    if mode == "central":
        artifacts = {name: pins[ENGINE] for name in (ENGINE, "balticporter-api", "balticporter-frontend-spoon", "balticporter-runtime")}
        artifacts.update({name: pins["lls"] for name in ("lls", "lls-io", "lls-port")})
        for artifact, version in artifacts.items():
            for suffix in ("_3", "_sjs1_3", "_native0.5_3"):
                require(not (ivy / "local" / "com.kubuszok" / (artifact + suffix) / version).exists(), "central mode would see local Ivy shadow artifacts")
                require(not (Path.home() / ".m2/repository/com/kubuszok" / (artifact + suffix) / version).exists(), "central mode would see Maven-local shadow artifacts")
    evidence = absolute(request.get("artifacts_dir"), "artifacts_dir")
    evidence.mkdir(parents=True, exist_ok=True)
    return launcher, evidence, ivy, pins


def owned_build(launcher, checkout, tasks, log, expected_version=None, before_publish=None, on_start=None):
    derived = None
    with log.open("w") as output:
        try:
            stopped = subprocess.run(launcher + [str(checkout), "shutdown"], stdout=output, stderr=subprocess.STDOUT)
            require(stopped.returncode == 0, f"pre-start sbt shutdown failed; see {log}")
            if on_start:
                on_start()
            for task in ([tasks] if isinstance(tasks, str) else tasks):
                if task == PUBLISH_COMMAND and before_publish:
                    before_publish()
                result = subprocess.run(launcher + [str(checkout), task], stdout=output, stderr=subprocess.STDOUT)
                require(result.returncode == 0, f"sbt failed; see {log}")
                if task == VERSION_COMMAND:
                    output.flush()
                    text = re.sub(r"\x1b\[[0-9;]*m", "", log.read_text())
                    versions = set(re.findall(r"^\[info\]\s+([A-Za-z0-9][A-Za-z0-9.+_-]*-SNAPSHOT)\s*$", text, re.MULTILINE))
                    require(len(versions) == 1, f"normal build version was missing or ambiguous; see {log}")
                    derived = versions.pop()
                    require(expected_version is None or expected_version == derived, "publication version differs from normal build-derived version")
        finally:
            shutdown = subprocess.run(launcher + [str(checkout), "shutdown"], stdout=output, stderr=subprocess.STDOUT)
            require(shutdown.returncode == 0, f"owned sbt shutdown failed; see {log}")
    return derived


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        json.dump(value, output, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
        temp = output.name
    os.replace(temp, path)


def publication_roots(ivy, version):
    roots = [ivy / "local/com.kubuszok" / (module + suffix) / version for module, suffix in PUBLICATIONS]
    require(all(path.resolve() == path and path.is_relative_to(ivy) for path in roots), "publication paths escape private Ivy home or contain symlinks")
    return roots


def prepare_publication(marker_path, identity, ivy, roots):
    if marker_path.exists():
        marker = json.loads(marker_path.read_text())
        require(marker.get("input_digest") == identity and marker.get("owned_paths") == [str(p) for p in roots], "foreign publication attempt marker")
    else:
        require(not any(p.exists() for p in roots), "unmarked target-version publication exists; preserved without changes")
        marker = {"input_digest": identity, "owned_paths": [str(p) for p in roots], "archives": []}
        atomic_json(marker_path, marker)
    if any(p.exists() for p in roots) or marker.get("active_archive"):
        archive = Path(marker.get("active_archive") or ivy / "landing-archives" / uuid.uuid4().hex)
        require(archive.resolve().is_relative_to(ivy / "landing-archives"), "publication archive escapes private Ivy home")
        archive.mkdir(parents=True, exist_ok=True)
        marker["active_archive"] = str(archive)
        atomic_json(marker_path, marker)
        for path in roots:
            if path.exists():
                destination = archive / path.parent.name
                require(path.is_dir() and not destination.exists(), "ambiguous owned publication archive")
                os.rename(path, destination)
        marker["archives"].append(str(archive))
        marker["active_archive"] = None
        atomic_json(marker_path, marker)


def reconcile_publication(receipt, identity, roots):
    require(receipt.get("schema_version") == SCHEMA and receipt.get("success") is True, "invalid publication receipt")
    require(receipt.get("input_digest") == identity, "publication receipt belongs to different inputs")
    artifacts = receipt.get("artifacts", [])
    require(len(artifacts) == len(roots), "publication receipt artifact set is incomplete")
    expected = {(root.parent.name, root.name) for root in roots}
    require({(a["artifact"], a["version"]) for a in artifacts} == expected, "publication receipt coordinates differ")
    for artifact in artifacts:
        root = next(r for r in roots if (r.parent.name, r.name) == (artifact["artifact"], artifact["version"]))
        require(artifact["group"] == "com.kubuszok", "publication receipt group differs")
        for field in ("pom", "jar"):
            path = Path(artifact[field])
            expected = root / ("poms" if field == "pom" else "jars") / (artifact["artifact"] + (".pom" if field == "pom" else ".jar"))
            require(path == expected and path.resolve() == path and path.is_file() and path.stat().st_size > 0, "publication receipt artifact escaped, symlinked or missing")
            require(hashlib.sha256(path.read_bytes()).hexdigest() == artifact[field + "_sha256"], "publication receipt artifact hash changed")


def version(request, checkout, head):
    require(not dirty(checkout), "version probe requires a clean captured commit")
    evidence = absolute(request.get("artifacts_dir", str(checkout / "target/landing-adapter")), "artifacts_dir")
    evidence.mkdir(parents=True, exist_ok=True)
    launcher, _ = toolchain(request, checkout)
    derived = owned_build(launcher, checkout, VERSION_COMMAND, evidence / "version.log")
    require(command(["git", "rev-parse", "HEAD"], checkout) == head and not dirty(checkout), "source changed during version probe")
    return {"head": head, "version": derived}


def source_hash(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r", b"")).hexdigest()[:16]


def policy_hash(root, include=lambda _: True):
    digest = hashlib.sha256()
    for path in sorted((p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".")), key=lambda p: p.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if include(relative):
            digest.update(relative.encode() + b"\0")
            digest.update(path.read_bytes().replace(b"\r", b"") + b"\0")
    return digest.hexdigest()[:16]


def upstream(checkout, name):
    relative = "original-src/" + name
    entry = command(["git", "ls-tree", "HEAD", relative], checkout).split()
    require(len(entry) >= 3 and entry[0] == "160000", f"recorded upstream gitlink missing: {relative}")
    if (checkout / relative / ".git").exists():
        require(command(["git", "rev-parse", "HEAD"], checkout / relative) == entry[2], f"checked out upstream differs: {relative}")
    return entry[2]


# These are the active generator scopes in build.sbt, excluding hand-written glTF/graphs.
EXT_INPUTS = {"noise": ("noise4j", "noise4j"), "guacamole": ("guacamole", "guacamole"),
              "anim8": ("anim8-gdx", "anim8"), "jbump": ("jbump", "jbump"), "vfx": ("gdx-vfx", "vfx"),
              "tools": ("libgdx", "tools"), "screens": ("libgdx-screenmanager", "screens"),
              "colorful": ("colorful-gdx", "colorful"), "ai": ("gdx-ai", "gdxai"),
              "regexodus": ("regexodus", "regexodus"), "textra": ("textratypist", "textra"), "visui": ("vis-ui", "visui")}


def extension_policy(name, package, relative):
    own = relative.startswith("src/main/scala/sge/port/ext/" + package + "/")
    if name != "guacamole":
        own = own or relative == name + "-derived-policy.tsv"
    if name in ("anim8", "jbump", "textra"):
        own = own or relative.startswith("overrides-ext/" + package + "/")
    if name == "ai":
        own = own or relative.startswith("overrides-ext/gdxai/")
    if name == "regexodus":
        own = own or relative.startswith("overrides-ext/regexodus-test/")
    if name == "screens":
        own = own or relative.startswith("src/main/scala/sge/port/ext/guacamole/")
    return own


def generated_sources(checkout, pins):
    policy = checkout / "sge-port"
    extension_only = lambda rel: rel.startswith(("src/main/scala/sge/port/ext/", "overrides-ext/", "ports/")) or (rel.endswith("-derived-policy.tsv") and "/" not in rel)
    core = (f"engine={pins[ENGINE]} base={pins['lls']} libgdx={upstream(checkout, 'libgdx')} "
            f"generator={source_hash(checkout / 'project/BalticPorterGen.scala')} "
            f"policy={policy_hash(policy, lambda rel: not extension_only(rel))} "
            f"provided={policy_hash(checkout / 'sge/src/main/scala')} jdk=25")
    expected = {"lls": core, "sge": core}
    ext_generator = source_hash(checkout / "project/BalticPorterExtGen.scala")
    for name, (module, package) in EXT_INPUTS.items():
        suffix = (f"{name}={upstream(checkout, module)} ext-generator={ext_generator} "
                  f"{name}-policy={policy_hash(policy, lambda rel: extension_policy(name, package, rel))}")
        if name in ("screens", "textra"):
            base = "guacamole" if name == "screens" else "regexodus"
            suffix += " " + expected["sge-" + base][len(core) + 1:]
        expected["sge-" + name] = core + " " + suffix
    ecs_policy = policy_hash(policy, lambda rel: rel.startswith(("src/main/scala/sge/port/ext/ashley/", "overrides-ext/ashley")) or rel == "ecs-derived-policy.tsv")
    expected["sge-ecs"] = (core + f" ashley={upstream(checkout, 'ashley')} "
                           f"ecs-generator={source_hash(checkout / 'project/BalticPorterEcsGen.scala')} ecs-policy={ecs_policy}")
    result = {}
    for module, marker in expected.items():
        root = checkout / "target" / ("balticporter-" + module)
        require((root / ".generated-marker").read_text().strip() == marker, f"generated input marker differs: {module}")
        if module == "sge-ecs":
            require((root / ".generated-test-marker").read_text().strip() == marker + " tests", f"generated test marker differs: {module}")
        files = sorted((root / "src_managed").rglob("*.scala"))
        require(files, f"generated sources missing: {module}")
        require(all(not p.is_symlink() and p.resolve().is_relative_to(root) for p in files), f"generated sources escape scope: {module}")
        manifest = [{"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]
        result[module] = {"marker": marker, "files": manifest}
    return {"runtime_mode": "vendored-core", "scopes": result}


def test_census(checkout, started):
    counts = {}
    required_suites = {}
    for report in sorted((checkout / "target/out").glob("*/scala-3.9.0/*/test-reports/TEST-*.xml")):
        if report.stat().st_mtime_ns < started:
            continue
        axis, _, module = report.relative_to(checkout / "target/out").parts[:3]
        suite = ET.parse(report).getroot()
        require(suite.tag == "testsuite", "unknown test report format")
        require(not suite.findall(".//failure") and not suite.findall(".//error"), "failed testcase in XML census")
        cases = suite.findall("testcase")
        require(int(suite.get("tests", "0")) == len(cases), "XML test count differs from named testcases")
        require(all(len(case.findall("skipped")) <= 1 for case in cases)
                and int(suite.get("skipped", "0")) == len(suite.findall("testcase/skipped")),
                "XML skipped count differs from named testcases")
        if axis == "jvm" and any(module == m and suite.get("name") == name for m, name, _ in SENSOR_SUITES + PHYSICS_SUITES):
            key = (module, suite.get("name"))
            require(key not in required_suites, "duplicate required JVM suite XML")
            required_suites[key] = (int(suite.get("tests", "0")), int(suite.get("skipped", "0")))
        row = counts.setdefault(axis, {}).setdefault(module, {"suites": 0, "tests": 0, "failed": 0, "errors": 0, "ignored": 0})
        row["suites"] += 1
        for field, attr in (("tests", "tests"), ("failed", "failures"), ("errors", "errors"), ("ignored", "skipped")):
            row[field] += int(suite.get(attr, "0"))
    for axis, suffix in (("jvm", "_3"), ("sjs1", "_sjs1_3"), ("native0.5", "_native0.5_3")):
        for module, published_suffix in PUBLICATIONS:
            if published_suffix != suffix or (module == "sge-extension-physics3d" and axis == "native0.5"):
                continue
            row = counts.get(axis, {}).get(module, {})
            require(row.get("tests", 0) > row.get("ignored", 0), f"no fresh executed test outcomes for {axis}/{module}")
    for module in ("sge-jvm-platform-api", "sge-test-android-robolectric"):
        require(counts.get("jvm", {}).get(module, {}).get("tests", 0) > 0, f"no fresh JVM test outcomes for {module}")
    for label, suites in (("sensor", SENSOR_SUITES), ("physics", PHYSICS_SUITES)):
        for module, name, minimum in suites:
            tests, ignored = required_suites.get((module, name), (0, 0))
            require(tests >= minimum and ignored == 0, f"required {label} suite lacks fresh executed cases: {name}")
    require(not any(r["failed"] or r["errors"] for modules in counts.values() for r in modules.values()), "failed test report in census")
    for modules in counts.values():
        for row in modules.values():
            row["executed"] = row["tests"] - row["ignored"]
    idle = []
    for classes in (checkout / "target/out").glob("*/scala-3.9.0/*/test-classes"):
        axis, _, module = classes.relative_to(checkout / "target/out").parts[:3]
        if any(classes.rglob("*.class")) and module not in counts.get(axis, {}):
            idle.append({"axis": axis, "module": module})
    require(not idle, f"compiled modules lack fresh XML outcomes: {idle}")
    return {"source": "fresh platform/module XML with named testcase count checked", "modules": counts,
            "compiled_without_fresh_report": [], "exclusion_reason": "physics3d has no Native test sources; FreeType has no JS axis; tools is JVM-only"}


def gate(request, checkout, head):
    launcher, evidence, _, pins = build_inputs(request, checkout)
    started = []
    log = evidence / "verify-local.log"
    owned_build(launcher, checkout, GATE_COMMAND, log, on_start=lambda: started.append(time.time_ns()))
    require(command(["git", "rev-parse", "HEAD"], checkout) == head and not dirty(checkout), "source changed during gate")
    require((checkout / "target/local-verification").read_text().strip() == head, "verifyLocal did not verify captured HEAD")
    result = {"platforms": ["jvm", "js", "native"], "log": str(log), "generated_sources": generated_sources(checkout, pins), "test_census": test_census(checkout, started[0]),
              "android": "bridge compilation and Robolectric in verifyLocal, plus both sensor unit suites; emulator IT is a separate required CI check"}
    output = evidence / "sge-gate.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    return {"success": True, "head": head, "mode": request["mode"], "evidence": {"path": str(output), "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), **result}}


def publish_local(request, checkout, head):
    launcher, evidence, ivy, _ = build_inputs(request, checkout)
    require(request["mode"] == "local" and ivy is not None, "publish-local requires private local mode")
    version = request.get("version")
    require(isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]*-SNAPSHOT", version), "publication requires explicit snapshot version")
    roots = publication_roots(ivy, version)
    inputs = {key: request.get(key) for key in ("head", "version", "dependencies", "sdkman_launcher", "mode")}
    inputs.update(pins=pin_data(checkout)[2], ivy_home=str(ivy),
                  adapter_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  options={key: value for key, value in request.get("adapter_options", {}).items() if key != "publication_receipt"})
    identity = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    receipt_path = evidence / "sge-publication.json"
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text())
        require(receipt.get("head") == head and receipt.get("version") == version and receipt.get("ivy_home") == str(ivy), "publication receipt identity differs")
        reconcile_publication(receipt, identity, roots)
        owned_build(launcher, checkout, VERSION_COMMAND, evidence / "publication-reconcile.log", expected_version=version)
        require(command(["git", "rev-parse", "HEAD"], checkout) == head and not dirty(checkout), "source changed during reconciliation")
        return {**receipt, "reconciled": True}
    marker = evidence / "sge-publication-attempt.json"
    owned_build(launcher, checkout, [VERSION_COMMAND, PUBLISH_COMMAND], evidence / "publish-local.log", expected_version=version,
                before_publish=lambda: prepare_publication(marker, identity, ivy, roots))
    require(command(["git", "rev-parse", "HEAD"], checkout) == head and not dirty(checkout), "source changed during publication")
    artifacts = []
    for module, suffix in PUBLICATIONS:
        root = ivy / "local/com.kubuszok" / (module + suffix) / version
        jars, poms = sorted((root / "jars").glob("*.jar")), sorted((root / "poms").glob("*.pom"))
        require((root / "ivys/ivy.xml").is_file() and len(jars) == len(poms) == 1, f"missing or ambiguous publication: {module}{suffix}")
        require(jars[0] == root / "jars" / (module + suffix + ".jar") and poms[0] == root / "poms" / (module + suffix + ".pom"), "publication filenames differ from coordinates")
        require(all(p.resolve() == p and p.stat().st_size > 0 for p in (jars[0], poms[0])), "publication artifact is empty or symlinked")
        pom = ET.parse(poms[0]).getroot()
        ns = {"m": "http://maven.apache.org/POM/4.0.0"} if pom.tag.startswith("{") else {}
        def value(name):
            return pom.findtext("m:" + name, namespaces=ns) if ns else pom.findtext(name)
        require((value("groupId"), value("artifactId"), value("version")) == ("com.kubuszok", module + suffix, version), "published POM coordinate mismatch")
        prefix = "m:" if ns else ""
        dependencies = pom.findall(f"{prefix}dependencies/{prefix}dependency", ns)
        for dependency in dependencies:
            group = dependency.findtext(prefix + "groupId", namespaces=ns)
            artifact = dependency.findtext(prefix + "artifactId", namespaces=ns) or ""
            if group == "com.kubuszok" and artifact.startswith("lls_"):
                require(dependency.findtext(prefix + "version", namespaces=ns) == pin_data(checkout)[2]["lls"], "published library links a stale upstream lls")
            require(not (group == "com.kubuszok" and artifact.startswith("balticporter-runtime")), "external runtime dependency contradicts vendored-core policy")
        if module == "sge":
            require(any(d.findtext(prefix + "groupId", namespaces=ns) == "com.kubuszok" and d.findtext(prefix + "artifactId", namespaces=ns) == "lls" + suffix for d in dependencies), "published core omits its upstream lls dependency")
        artifacts.append({"group": "com.kubuszok", "artifact": module + suffix, "version": version,
                          "pom": str(poms[0]), "jar": str(jars[0]),
                          "pom_sha256": hashlib.sha256(poms[0].read_bytes()).hexdigest(),
                          "jar_sha256": hashlib.sha256(jars[0].read_bytes()).hexdigest()})
    receipt = {"schema_version": SCHEMA, "success": True, "head": head, "version": version, "ivy_home": str(ivy), "artifacts": artifacts,
               "input_digest": identity, "publication_receipt": str(receipt_path)}
    atomic_json(receipt_path, receipt)
    return receipt


def main():
    try:
        require(len(sys.argv) == 2, "usage: landing-adapter.py describe|version|repin|gate|publish-local")
        request = json.load(sys.stdin)
        require(isinstance(request, dict), "request must be an object")
        checkout, head = context(request)
        operation = sys.argv[1]
        if operation == "describe":
            result = describe(checkout)
        elif operation == "version":
            result = version(request, checkout, head)
        elif operation == "repin":
            result = repin(request, checkout)
        elif operation == "gate":
            result = gate(request, checkout, head)
        elif operation == "publish-local":
            result = publish_local(request, checkout, head)
        else:
            raise ValueError("unsupported operation")
        print(json.dumps({"schema_version": SCHEMA, **result}))
    except (ValueError, TypeError, AttributeError, KeyError, OSError, subprocess.SubprocessError, ET.ParseError) as error:
        print(str(error), file=sys.stderr)
        print(json.dumps({"schema_version": SCHEMA, "success": False, "error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
