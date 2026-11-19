# CLAUDE.md

SGE (Scala Game Engine) is a cross-platform Scala 3 port of LibGDX targeting
JVM, Scala.js (browser), Scala Native, and Android. 539 of 605 core files
converted, 0 not started, 66 skipped (stdlib replacements), 0 deferred.
152 backend files: 124 done, 14 deferred (iOS), 14 skip.

## Build Rules

- Scala **3.9.0**, compiler flags: `-deprecation -feature -no-indent -Werror`
- **Linter flags**: `-Wimplausible-patterns -Wrecurse-with-default -Wenum-comment-discard -Wunused:imports,privates,locals,patvars,nowarn`
- **Braces required** (`-no-indent`): `{}` for all `trait`, `class`, `enum`, method defs
- **Split packages**: `package sge` / `package graphics` / `package g2d` (never flat)
- **No `return`**: use `scala.util.boundary`/`break`
- **No `null`**: use `Nullable[A]` opaque type (from `lowlevel.Nullable`). **Never use `orNull`** except at Java interop boundaries (requires `@nowarn` + comment)
- **No comment removal**: preserve all original comments
- **No `scala.Enumeration`**: use Scala 3 `enum`, preferably `extends java.lang.Enum`
- **Case classes must be `final`**: all `case class` declarations require `final`
- **No Java-style getters/setters**: no-logic `getX()`/`setX(v)` → public `var x`; with-logic → `def x: T` + `def x_=(v: T): Unit`
- **`(using Sge)` propagation**: pass `Sge` context wherever needed (replaces LibGDX global `Gdx.*`). Add `(using Sge)` to **class constructors** so it's available in all methods. Never leave TODOs for missing Sge. Sge is effectively a per-application singleton passed explicitly instead of via globals.
- **Fix bugs, don't work around them**: when a test reveals a pre-existing bug in the codebase, fix the bug in the source code — never patch the test to avoid it
- **All 4 platforms are baseline**: JVM, JS, Native, Android — changes must be non-regressing on all
- Use `re-scale` commands or `sbt --client` — never bare `sbt` (avoids the JVM startup tax on every invocation)
- **sbt server stuck?** kill with `re-scale proc kill --kind sbt --dir .`, fix the cause, retry
- The `sbt` plugin (kubuszok/agent-skills, enabled in `.claude/settings.json`) refuses bare/batch `sbt` and
  multi-argument `sbt --client`, and shuts the worktree's sbt server down when a session or subagent ends;
  its `sbt-server` / `sbt-gotchas` skills cover the server and sbt 2 caching
- **Porting is binary — 100% or not done**: Every method, every branch, every edge case in the original must be ported. A file at 74% coverage is incomplete, not "mostly done". Do not rationalize partial work as acceptable. Do not describe missing logic as "low priority" or "diminishing returns". If the original has it, the port must have it.

## Project Structure

| Directory | Purpose |
|-----------|---------|
| `sge/` | Core library (projectMatrix: JVM/JS/Native). Depends on `lls` for `lowlevel.*` types. |
| `sge-jvm-platform/` | JVM platform modules: `api/`, `jdk/`, `android/` (merged into sge JAR) |
| `sge-extension/freetype/` | FreeType font extension (JVM/Native; JS intentionally dropped, ISS-553) |
| `sge-extension/physics/` | 2D physics via Rapier2D (JVM/JS/Native) |
| `sge-extension/tools/` | TexturePacker CLI (JVM-only) |
| `sge-build/` | sbt plugin (SgePlugin, AndroidBuild, packaging) |
| `sge-test/` | Tests: integration, regression, android-smoke, browser |
| `demos/` | 11 feature demos (separate sub-build) |
| `original-src/` | Reference sources (not compiled). **Never fetch from GitHub.** |
| `original-src/libgdx/` | Local LibGDX reference source |
| `.rescale/` | Per-project re-scale config + data |
| `.rescale/data/` | TSV databases (migration, issues, audit) |
| `.rescale/claude-hooks.yaml` | (optional) per-project hook overrides |
| `.rescale/doctor.yaml` | (optional) dev-environment bootstrap steps |
| `.rescale/runners.yaml` | (optional) test-runner adapters |
| `docs/` | Architecture, conversion guides |

## Generated Code (Baltic Porter)

sge-core is mechanically ported from libGDX Java sources by
[Baltic Porter](https://github.com/kubuszok/balticporter). A `sourceGenerator` in
`build.sbt` calls `BalticPorterGen.generate` which runs the full porting engine at
build time. Output goes to `target/balticporter-sge/src_managed/main/scala`.

The engine names no library. **How libGDX is ported is sge's own policy, in `sge-port/`**:
- `sge-port/src/main/scala/sge/port/` — the policy (`LibgdxLadder`: the steps, drops, renames and
  phases; `AddedMembers`: the hand-port members spliced into generated classes as committed inline
  text; `derived-policy.tsv`: the frozen naming-convention derivation), compiled into the meta-build
  by `project/build.sbt`, so a policy change needs no new engine artifact;
- `sge/src/main/scala/` — also read by the port (`providedSources`): a dropped libGDX type whose
  replacement sge compiles itself (`Pool`, `Pixmap`, `Net`, `Skin`, the platform ops, …) is read
  there for its surface and never copied, so each replacement has ONE home. Never copy such a file
  into `sge-port/overrides/`;
- `sge-port/overrides/<step>/` — the hand-written files the policy injects by path, only those sge's
  own tree does not hold (5: the `Sge` context, `LlsExtensions`, `Timer`, `G3dBinaryModelLoader`,
  the reflection-free `LegacyJson`; each one's reason is an ISS-894..901 row, or ISS-871). They are covenanted and scanned like every ported file (`sge-port/overrides` is
  a `.rescale/scan-targets.txt` root; a by-design refusal there is a `skip-policy` entry AND a
  covenant-gate baseline row). The policy sources are not: they have no Java original, and the
  shortcut scanner reads the body templates they hold as code.
The lls base's policy is lls's own: the `lls-port` artifact, at the version of the lls dependency
(`Versions.lls`). No hand-port extraction from git history is needed at build time.

Generated extensions: `sge-ecs` (ashley, `project/BalticPorterEcsGen.scala`), `sge-noise` (noise4j),
`sge-jbump` (jbump), `sge-anim8` (anim8-gdx), `sge-vfx` (gdx-vfx), `sge-colorful` (colorful-gdx), `sge-visui` (vis-ui), `sge-ai` (gdx-ai) and `sge-textra` (textratypist, with its regex engine RegExodus generated into the same module as a base of its own; the last six dependents of sge-core, visui keeping
its hand-written skin registry `VisUISkinReaders` beside the generated tree) — all but ecs through `project/BalticPorterExtGen.scala`,
which ports any extension from its submodule — as a base of its
own or as a dependent of sge-core — into `target/balticporter-sge-<id>`. An extension's spelling
policy is frozen in `sge-port/<id>-derived-policy.tsv`, derived from its hand port before that was
deleted. The simple-graphs policy is on sge's paths and its frozen policy is committed, but it is
not wired yet (ISS-906 API decision). guacamole (`original-src/guacamole`, screenmanager's second
dependency) is generated into `sge-screens` as a dependent of sge-core (`sge.guacamole`; the four types it
drops by design are ISS-908), and screenmanager beside it as a dependent of sge-core and guacamole
(`sge.screen`). `sge-tools` (gdx-tools' texture packer, JVM only) is generated as a dependent of
sge-core, its settings read by a typed reader the policy adds (ISS-914). `sge-controllers` and `sge-freetype` stay hand-written by decision
(ISS-912, ISS-913). The files only an extension reads (`src/main/scala/sge/port/ext/`,
`overrides-ext/`, `ports/`, `<id>-derived-policy.tsv`) are outside sge-core's fingerprint and inside
that extension's. The other extension policies (gltf, vis-ui-usl)
still extend the older full-port core policy under `sge-port/src/main/scala/sge/port/{full,ext}`,
with override files in `sge-port/overrides-full/` and `sge-port/overrides-ext/<lib>/`; the port
configurations left under `sge-port/ports/` still carry the engine checkout's paths.

Requirements:
- `original-src/libgdx` submodule checked out (upstream Java sources)
- the `balticporter-engine` snapshot pinned in `project/plugins.sbt` (`lls-port` follows `Versions.lls`)
- JDK 25 for the sbt server (the generated code depends on the JDK major) and `cs` on the PATH

The generated tree is reused while `target/balticporter-sge/.generated-marker` matches the engine
and lls-port pins, the libGDX commit, the generator source, hashes of `sge-port/**` (minus the extension-only files) and
`sge/src/main/scala/**` and the JDK major. The policy Scala runs from the classes the server compiled at load,
so after editing `sge-port/src/main/scala` the generator refuses until `reload` (it compares the loaded
`sge.port.CompiledPolicy.sourceHash` with the sources on disk). CI
generates it once (the `generate` job) and every other job restores it — those jobs have no submodule.

Rules:
- **Never edit generated files** — change the policy in `sge-port/` (or, for a translation rule every
  library would want, the engine), then regenerate.
- `sge/src/main/scala/` holds hand-written code that compiles as-is (platform glue, overrides).
- Regenerate: delete `target/balticporter-sge/.generated-marker` or pass `-Dbalticporter.forceRegen=true`;
  `sbt --client generatePort` runs the generation alone.
- Before any push: commit, then `sbt --client verifyLocal` (JVM, Scala.js and Scala Native tests; it
  records the verified commit in `target/local-verification`). A hook refuses the push otherwise.
- The procedures — tracing a generated defect to the rule that produced it, bumping the engine pin,
  driving sbt 2, what CI does with the generated tree — are skills of the `baltic-porter` Claude Code
  plugin (kubuszok/agent-skills) this repository enables (`.claude/settings.json`):
  `baltic-porter-generated-code`, `baltic-porter-root-cause-port`, `baltic-porter-consumer-ci`,
  `baltic-porter-sbt2-client`, `baltic-porter-cross-platform-port`.

## CLI Toolkit: `re-scale`

**Use `re-scale` commands for all development tasks.** The PreToolUse hook
(the `baltic-porter` plugin's guard) refuses a few commands — if denied,
use the suggested alternative.

Source repo: <https://github.com/kubuszok/re-scale>. Installed
automatically by the `re-scale-porting` plugin's SessionStart hook — it
installs the pinned version with Coursier into
`~/.local/share/re-scale/<VERSION>/bin` and adds it to PATH for the session.

| Command | Purpose |
|---------|---------|
| `re-scale build compile [--module M] [--jvm/--js/--native/--all] [--errors-only]` | Compile via `sbt --client` |
| `re-scale build compile-fmt` | Run scalafmt then compile |
| `re-scale build fmt` | Run `scalafmtAll` |
| `re-scale build publish-local [--module M] [--jvm/--js/--native/--all]` | Publish to local Maven |
| `re-scale build kill-sbt` | Shut down the sbt server |
| `re-scale test unit [--module M] [--jvm/--js/--native/--all] [--only SUITE]` | Run unit tests |
| `re-scale test verify` | Compile every module on every platform (JVM × JS × Native) |
| `re-scale enforce shortcuts [--src DIRS] [--file F] [--covenanted]` | Scan for shortcut/stub markers |
| `re-scale enforce stale-stubs [--src DIRS]` | Two-pass scan for stale "not yet ported" comments |
| `re-scale enforce verify --file <path> \| --all` | Re-verify covenanted file(s) |
| `re-scale enforce skip-policy [list \| add <path> <tool>]` | Manage the skip-policy allow list |
| `re-scale enforce compare --port <scala> --source <java> [--strict]` | Cross-language method-set + body comparison |
| `re-scale git status/diff/log/blame/branch/tags` | Git read-only |
| `re-scale git stage/commit/push` | Git write |
| `re-scale git gh pr list/view/diff/checks` | GitHub PR operations |
| `re-scale git gh issue list/view` | GitHub issues |
| `re-scale git gh run list/view/log` | GitHub CI runs |
| `re-scale git gh api <endpoint>` | GitHub API |
| `re-scale db migration list/get/set/stats` | Migration database |
| `re-scale db issues list/add/resolve/stats` | Issues database |
| `re-scale db audit list/get/set/stats` | Audit database |
| `re-scale db merge --target <tsv> --source <tsv> [--strategy ...]` | Cross-branch TSV reconciliation |
| `re-scale proc list [--kind sbt\|java\|metals] [--dir DIR]` | List sbt/java/metals processes with cwd |
| `re-scale proc kill --pid N \| --kind ... --dir DIR` | Targeted process termination |
| `re-scale doctor [--ci]` | Run `.rescale/doctor.yaml` bootstrap steps |
| `re-scale runner <name> [--mode MODE] [args...]` | Dispatch a runner from `.rescale/runners.yaml` |

Use `re-scale db` for all migration/issues/audit queries — never read TSVs by hand.

### SGE-specific workflows via runners

All sge-specific test/build workflows (Android, browser, native release,
demo packaging) are wired through `.rescale/runners.yaml`. Run
`re-scale runner list` for the live catalogue. The dev-environment
bootstrap (JDK, sbt, node, freetype, zig, rust targets, cargo-zigbuild,
playwright, Android SDK) lives in `.rescale/doctor.yaml` — run
`re-scale doctor` to check, `re-scale doctor --ci` for non-interactive.

The TSV data files (`.rescale/data/{audit,issues,migration}.tsv`) survived
the migration unchanged. See
<https://github.com/kubuszok/re-scale/blob/master/docs/cross-flavor-diff.md>
for the rationale.

## Bash Restrictions

These are conventions; the `re-scale-hooks` plugin that would enforce them
is not enabled here, because its default rules deny `git rebase`, `rm` and
pipes the rebase-only workflow needs. Only `re-scale`, `sbt --client`,
`git`, `cargo`, `npm`, `npx`, and `scala-cli` are used directly. All other
commands are avoided or replaced by dedicated tools:

- **Denied**: `python`/`python3`, `kill`/`pkill`, `rm -rf`, `sbt` (without `--client`)
- **Redirected to tools**: `grep`→Grep, `find`/`ls`→Glob, `cat`/`head`/`tail`→Read, `sed`/`awk`→Edit
- **Use `re-scale`** for builds, tests, git, process management, enforcement, and database queries
- **Use dedicated tools** (`Grep`, `Glob`, `Read`, `Edit`) for code search and file operations
- **Path normalization**: `/opt/homebrew/bin/rg` is treated the same as `rg` — full paths don't bypass rules

Per-project rule overrides live at `.rescale/claude-hooks.yaml`.

## Tooling

| Tool | Purpose |
|------|---------|
| `re-scale` | CLI toolkit — builds, tests, git, enforce, databases, process management, doctor, runner |
| `metals` MCP server | Compile, search, inspect, format. Provided by the `metals` plugin (one `metals-mcp` per worktree, installed and stopped by the plugin's hooks; see its `metals-mcp` skill) |
| `context7` MCP | External library docs (LWJGL, scala-js-dom, etc) |
| `./original-src/libgdx/` | Local reference source. **Never fetch from GitHub.** |
| `../lls/` | [lls](https://github.com/kubuszok/lls) (lowlevel-scala) local checkout. Shared zero-allocation types extracted from `sge.utils.*`. Changes to `lowlevel.*` types go to lls, not sge. |

## Skill Dispatch Rules

Load the relevant skill when working on specific areas — this avoids polluting context
with information that isn't needed for the current task.

| Context | Skill to load |
|---------|---------------|
| Converting a Java file to Scala | `/re-scale-porting:re-scale-porting-guide-conversion` |
| Code style, license headers, formatting | `/re-scale-porting:re-scale-porting-guide-code-style` |
| Replacing return/break/continue | `/re-scale-porting:re-scale-porting-guide-control-flow` |
| Nullable patterns, null safety | `/re-scale-porting:re-scale-porting-guide-nullable` |
| LibGDX→SGE class/package renames | `/guide-type-mappings` |
| Post-conversion verification | `/re-scale-porting:re-scale-porting-guide-verification` |
| Platform-specific code (JVM/JS/Native) | `/arch-platforms` |
| FFI issues, native code bugs | `/arch-ffi` |
| sbt build config, projectMatrix | `/arch-build` or `/arch-cross-platform` |
| Graphics architecture, ANGLE | `/arch-graphics` |
| Android-specific code | `/arch-android` |
| Rust native ops, C ABI bridge | `/arch-native-bridge` |
| Packaging, distribution, releases | `/arch-packaging` |
| Opaque types, API improvements | `/guide-improvements` |
| Types from `lowlevel.*` (MkArray, Nullable, ArrayView, DynamicArray, collections) | `/guide-lls-types` |
| Auditing a file | `/re-scale-porting:re-scale-porting-audit-file <path>` |
| Auditing a package | `/re-scale-porting:re-scale-porting-audit-package <pkg>` |
| Finding code issues | `/re-scale-porting:re-scale-porting-find-issues` |
| Fixing enforcement gaps | `/re-scale-porting:re-scale-porting-gap-fix <path>` |
| Migration progress | `/re-scale-porting:re-scale-porting-check-progress` |

## Conversion Guides

- [Conversion rules](docs/contributing/conversion-rules.md) — 9-step procedure (19 type adjustment rules)
- [Type mappings](docs/contributing/type-mappings.md) — package/class renames, skipped classes
- [Code style](docs/contributing/code-style.md) — license header template, formatting
- [Nullable guide](docs/contributing/nullable-guide.md) — `Nullable[A]` opaque type
- [Control flow guide](docs/contributing/control-flow-guide.md) — `boundary`/`break` patterns
- [Verification checklist](docs/contributing/verification-checklist.md) — post-conversion checks

## Source Reference

Path mapping: `com/badlogic/gdx/<path>.java` → `sge/src/main/scala/sge/<path>.scala`

## Audit System

Per-file audit trail comparing every SGE Scala file against its LibGDX Java source.
Each audited file gets a `Migration notes:` block in its header comment.

- **Skills**: `/re-scale-porting:re-scale-porting-audit-file <path>`, `/re-scale-porting:re-scale-porting-audit-package <pkg>`, `/re-scale-porting:re-scale-porting-audit-status [pkg]`
- **Database**: `re-scale db audit stats`, `re-scale db audit list --package <pkg>`
- **Statuses**: `pass`, `minor_issues`, `major_issues`, `not_ported`
- **In-file notes**: `Renames`, `Merged with`, `Convention`, `Idiom`, `TODOs`, `Audited` date
- **Progress tracking**: `memory/audit-progress.md`

## Covenant Verification

Audited files should also carry a `Covenant: full-port` header block. The
covenant captures the file's *baseline contract* — line count, public method
set, source reference — and `re-scale enforce verify` re-checks that
contract on every run. A file that loses a public method or grows shortcut
markers (TODO, FIXME, ???, throw NotImplementedError, null-cast outside Java
interop, etc.) **fails** verification until either fixed or re-baselined.

This catches the failure mode where an agent "ports" a file by stubbing,
deferring, or simplifying chunks of work to mark conversion done quickly.

- **Re-verify a single file**: `re-scale enforce verify --file <path>`
- **Re-verify all covenanted files**: `re-scale enforce verify --all`
- **Scan covenanted files for shortcut growth**: `re-scale enforce shortcuts --covenanted`
- **Whitelist a legitimate exemption** (Java interop boundary, intentional
  `UnsupportedOperationException` like gdx-ai's `NullLimiter`, platform stubs):
  `re-scale enforce skip-policy add <path> shortcuts --reason "..."`

Covenant header format (added inside the existing file header comment block):

```
 * Covenant: full-port
 * Covenant-baseline-loc: 1234
 * Covenant-baseline-methods: foo,bar,baz
 * Covenant-source-reference: com/badlogic/gdx/.../Foo.java
 * Covenant-verified: 2026-04-08
```

`/re-scale-porting:re-scale-porting-audit-file` and `/re-scale-porting:re-scale-porting-verify-file` bake the covenant header automatically when
a file is audited as `pass`. CI runs `re-scale enforce verify --all` as a
gate.

## CI Pipeline

~20 jobs in `.github/workflows/ci.yml`. Key patterns:

| Job group | Platforms |
|-----------|-----------|
| JVM tests + coverage | linux-x86_64, linux-aarch64, macos-aarch64, windows-x86_64 |
| Scala Native tests | linux-x86_64, linux-aarch64, macos-aarch64, windows-x86_64 |
| Native FFI IT | linux-x86_64, linux-aarch64, macos-aarch64, windows-x86_64 |
| Release verification | linux (both archs, native), macos-aarch64 (native), windows-x86_64 (JVM) |
| Android tests | ubuntu-latest (x86_64 emulator) — smoke + Pong demo APK |
| Browser/JS | ubuntu-latest — Scala.js tests, Playwright smoke, browser packaging |
| Demo compilation | ubuntu-latest — all 11 demos × JVM + JS + Native |

**CI-specific mechanisms:**
- **Withdrawn platforms (2026-07-16, revisit post-0.1.0)**: macos-x86_64 (Apple ended Intel support) and windows-aarch64 (Scala Native can't target it; tiny JVM user share) are no longer tested on CI. Release artifacts still ship untested. See docs/architecture/platform-targets.md.
- Demos always consume published sge-build plugin (`sbt --client "reload; publishLocal"` in sge-build/ required after plugin changes)
- `SGE_SKIP_NATIVE_VALIDATION=true` — skip native lib validation when only Android/subset libs present
- `matrix.native` flag — controls which verify-release steps run per platform (native link, static curl)
- ANGLE shared libs built in sge-native-providers repo, distributed as provider JARs
- Native lib stubs (libobjc on Linux, companion .lib on Windows) are embedded in provider JARs
- Windows curl uses MSVC-built static libs from kubuszok/curl-natives (real HTTP, not stubs)

**Known CI limitations (excluded from pass/fail):**
- Android: FILEHANDLE_TYPES, TOUCH_DISPATCH, LIFECYCLE (CLIPBOARD lifted 2026-07-18 and JSON_XML lifted 2026-09-16 — both pass on the x86_64 emulator frame phase, now required checks; ISS-701/ISS-694)
- Windows aarch64 + macOS x86_64: testing withdrawn entirely (see above)
- Scaladoc: disabled (`packageDoc/publishArtifact := false`); non-blocking probe monitors upstream fix

## Documentation

| Path | Content |
|------|---------|
| `docs/contributing/` | All conversion guides, code style, tooling |
| `docs/architecture/` | Platform targets, backend analysis |
| `docs/improvements/` | Type safety, API design improvements |
| `.rescale/data/` | TSV databases (migration, issues, audit) |
