# Landing adapter

`scripts/landing-adapter.py` owns SGE dependency pins, build proof and private
library publication for the generic landing controller. It performs no commit,
push, PR update or merge. Configure an owned isolated checkout; it deliberately
shuts down that checkout's surviving sbt server before building. Other SGE
worktrees, including unfinished glTF work, are outside this adapter's scope.

Invoke one operation (`describe`, `version`, `repin`, `gate`, `publish-local`) with
one schema-version-1 JSON request on stdin. The adapter returns one JSON object
on stdout and diagnostics on stderr. A nonzero exit blocks the landing. Requests
require absolute `checkout` and its exact current full `head`.

The two owned pin keys are `balticporter-engine` and `lls`. The engine has two
explicit declarations in `project/plugins.sbt`: the library and its eviction
override. They must agree and are repinned together. `lls` is the independent
`project/Versions.scala` value; the meta-build dynamically reads the same value
for `lls-port`. It must remain distinct from the engine's version. `repin` requires
`pins` and `expected_pins` with exactly these keys. It edits only those declarations
and refuses unrelated dirty or untracked sources. The controller signs the result.

Runtime policy is explicitly `adapter_options.runtime_policy: "vendored-core"`.
Core and the base port vendor the required support types; extensions use
`RuntimeMode.Dependency` to read core's support types. There is no separate runtime
artifact version to invent or align. The adapter checks these generator contracts
and rejects an external runtime pin. A pending complete repin can be reconciled;
an ambiguous or partial source repin remains blocked for inspection.

Build requests additionally provide `mode` (`local` or `central`), absolute
`artifacts_dir`, an explicit private `ivy_home`, and a trusted absolute
`sdkman_launcher` argument prefix. `dependencies` contains captured node IDs with
full heads and actual versions. `adapter_options.dependency_nodes` explicitly maps
`engine` and `lls` to distinct configured node IDs. Their versions must match the
corresponding source pins; no downstream names are assumed by the controller.

The SDKMAN launcher receives `--ivy-home`, its absolute path, the checkout, and one
sbt command string. SGE's tracked `.sdkmanrc` selects `java=25.0.2-zulu`. The Ivy
path cannot contain whitespace, quotes or backslashes. No caller environment
prefix or tracked build-option edit is needed. A source Ivy property or repository
override is refused. The user's default Ivy home is never selected. Use the shared
private publication home for local batch proof and a separate empty home for
central proof. Central mode refuses same-version engine and LLS artifacts in that
Ivy home or Maven local, rather than treating local shadow artifacts as remote proof.

Each owned build first invokes SDKMAN `shutdown`, then starts with the selected
JDK/Ivy options, and invokes the same launcher's `shutdown` in `finally`. A failed
pre-start or final shutdown prevents success. This prevents a server surviving a
killed local-proof process from retaining its old repository settings during a
later central gate. Never point the adapter at another owner's running checkout.

`gate` requires a clean committed source tree and runs one SDKMAN command string:

```text
verifyLocal; sge-android-smoke/testOnly sge.smoke.FirstAccelerometerSampleSuite; sge-it-android/testOnly sge.android.AndroidSensorBaselineSuite
```

It rechecks source identity and requires `target/local-verification` to name
the captured head. The alias runs formatting, JVM tests, Scala.js tests, Native
tests, and the Android bridge compile/Robolectric lane. Platform evidence is
`jvm`, `js`, and `native`. Actual Android emulator integration, native FFI/runtime,
desktop integration, packaging and documentation retain their separate required
CI checks reported by `describe`; local proof does not claim those remote checks.

Gate evidence includes fresh XML outcomes by platform and module. Freshness begins
after pre-start shutdown, so reports from a finishing old server cannot count.
Named testcase counts must agree with the XML summary; failures, errors, missing
required modules and unexplained compiled suites without fresh XML stop the gate.
`tests` counts named XML cases, `ignored` counts skipped cases, and `executed` is
their difference. Suites remain a separate count. Required modules must execute
at least one case. FreeType has no JS axis, tools is JVM-only, and physics3d has
only JVM/JS test sources; these actual build differences are explicit exclusions.
JVM platform API and Robolectric reports are required too. The two appended pure
sensor suites are outside that alias: their named fresh XML must contain at least
three and two real, unignored cases respectively. A zero-case or stale report cannot
satisfy them. If either appended task fails, the whole gate fails even when
`verifyLocal` already wrote its stamp; owned server shutdown still runs.

Generated-input proof checks every active marker against exact inputs: engine and
independent LLS policy pins, recorded upstream gitlinks, JDK 25, generator source,
core policy and provided-source hashes, extension policy hashes and base-extension
fingerprints. It records file hashes for all 15 generated scopes, including the
LLS base, core, ECS, guacamole/screens and RegExodus/Textra. The ECS test marker is
also required. The current hand-written glTF/graphs modules and standalone
RegExodus test project are not silently presented as wired generated/test lanes.
Generated files are never edited by the adapter.

`version` runs normal `show sge/version` for the published core under SDKMAN, shuts down, and
returns the actual consumer dynver. It does not substitute full-head engine
snapshot syntax. Resolve it after the signed repin commit, because that commit
changes dynver. `publish-local` re-probes the captured version before plain
`root/publishLocal`, the explicitly scoped aggregate task, with no version override.
The probe uses the published project's setting because plugin project settings
can override the fallback `ThisBuild / version` value.

Root publication has 51 library coordinates: `sge` on JVM/JS/Native, and 17
`sge-extension-*` libraries. FreeType publishes JVM/Native, tools publishes JVM,
and the other extensions publish all three. Every expected POM/primary JAR and
Ivy descriptor must exist; coordinates, filenames, nonempty files and content
hashes are checked. Published core POMs must reference the actual independent
LLS version and must not introduce an external runtime dependency. The separate
`sge-build` sbt-plugin build is not part of root `publishLocal`; its scripted and
release publication checks remain explicit CI obligations.

Publication returns structured artifacts with `group`, `artifact`, `version`,
canonical `pom`/`jar` paths and both SHA256 digests. A complete receipt is atomically
saved under `artifacts_dir/sge-publication.json` before stdout. Retry verifies
identity, coordinates, paths and hashes, rechecks normal dynver, and reconciles
without publishing again. A durable attempt marker claims only absent exact
target-version directories. An interrupted owned attempt preserves partial files
in a unique private `landing-archives` directory before republishing; archive
progress is durable. Foreign, symlinked or unmarked target directories are refused
and preserved. No shared cache or other artifact version is cleared.

Run the isolated tests with:

```sh
python3 -m unittest discover -s scripts/tests -p test_landing_adapter.py
```

They use synthetic build/Git boundaries and launch no JVM or network operation.
The prepared adapter still requires a real committed SDKMAN build/publication
integration run and refreshed remote CI before landing.
