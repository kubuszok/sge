# Maven Central transport on CI

The shared setup-scala action selects the versioned
`.github/ci/maven-central-mirror.properties` through `COURSIER_MIRRORS` before any
Coursier invocation. It uses Google's documented public Maven Central mirror for
the two Central roots only. Artifact coordinates, versions and checksum checks
stay the same; local, Sonatype snapshots, Google Android and sbt plugin resolvers
retain their existing definitions. No whole-build repository override is used.

This addresses measured HTTP429 failures both in `cs install --contrib sbt` and
in sbt resolving Robolectric test dependencies. Some responses requested delays
of more than ten hours, so immediate retries of the same host are insufficient.

The explicit absolute configuration path avoids differing macOS/Windows/Linux
configuration-directory defaults and remains valid when commands run from the
root, sge-build or demos. GitHub exports it to subsequent steps of the same job.
Local builds do not acquire a new environment setting. Missing configuration
fails setup instead of silently falling back to the blocked endpoint.

Coursier2.1.25-M26 documents `COURSIER_MIRRORS`; sbt2.1.2 explicitly loads the same
mirror configuration even when its repository list comes from build resolvers.
`COURSIER_REPOSITORIES` changes CLI defaults and is not an equivalent substitute.
Robolectric4.18.1 already falls back to this Google mirror in its separate runtime
downloader and retains SHA512 checks; no runtime-property change is needed here.

Sources:

- [Google-hosted Maven Central mirror](https://docs.cloud.google.com/docs/buildpacks/java#google-cloud-hosted-maven-central-mirror)
- [Coursier mirror configuration](https://get-coursier.io/docs/other-mirrors)
- [Exact Coursier2.1.25-M26 environment support](https://github.com/coursier/coursier/blob/v2.1.25-M26/modules/coursier/jvm/src/main/scala/coursier/CoursierEnv.scala)
- [Exact sbt2.1.2 mirror loading and resolution](https://github.com/sbt/sbt/blob/v2.1.2/lm-coursier/src/main/scala/lmcoursier/internal/ResolutionRun.scala)
- [Robolectric4.18.1 runtime fallback](https://github.com/robolectric/robolectric/blob/robolectric-4.18.1/plugins/maven-dependency-resolver/src/main/java/org/robolectric/internal/dependency/MavenDependencyResolver.java)

Offline verification: `python3 -B .github/scripts/test-sbt-guarded.py`. Tests check
the exact mapping, environment setup from root/nested directories with spaces,
setup ordering, missing configuration, and the existing retry/failure guards.

Before landing, compare public mirror POM bytes and JAR checksum sidecars with
already verified Central-cache files, then run the exact-head CI matrix, including
fresh bootstrap and Robolectric resolution. The sbt launcher's own boot resolver
is a separate layer from its Coursier dependency resolver; a fresh runner must
also prove that boot path. Hosted macOS ARM runner capacity is a separate issue:
this transport change does not alter runner labels or remove any required check.
