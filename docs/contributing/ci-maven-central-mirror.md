# Maven Central transport on CI

The shared setup-scala action installs coursier, the JVM and sbt with the organization-wide
[`kubuszok/github-actions/setup-scala`](https://github.com/kubuszok/github-actions/tree/main/setup-scala)
action, in one step. It makes every JVM tool of the job try Google's public Maven Central mirror
first and keep `repo1.maven.org` as a fallback:

- `cs` and scala-cli: `COURSIER_REPOSITORIES=ivy2Local|<mirror>|central`;
- the sbt install itself (`cs install sbt`): app versions are looked up on the mirror only. `cs install`
  merges the version lists of every repository in the app's descriptor, and the coursier/apps
  descriptors name only `central`, so `-r <mirror>` alone still sends that lookup to repo1. setup-scala
  installs from a local channel whose descriptors list only the mirror, and falls back to a plain
  `cs install` if that fails;
- the sbt launcher (boot jars): `~/.sbt/repositories`;
- sbt builds and meta-builds: a global setting that puts the mirror in Maven Central's place in
  `externalResolvers` and `sbtResolvers`, and moves Maven Central (repo1) to the end of the chain.
  Coursier asks every repository before the one that has an artifact, so with repo1 second, each
  SNAPSHOT module went through repo1 first and waited out its 429s: a release check resolving a fresh
  snapshot once sat silent for 45 minutes.

The step runs with `cache: false`: only the snapshot directory is cached, by the step before it.

Artifact coordinates, versions and checksum checks stay the same; local, Sonatype snapshots,
Google Android and sbt plugin resolvers keep their existing definitions and places. No
whole-build repository override is used, and local builds are unaffected.

This addresses measured HTTP 429 failures both in `cs install --contrib sbt` and in sbt resolving
Robolectric test dependencies. Some responses requested delays of more than ten hours, so
immediate retries of the same host are insufficient. Coursier retries a repository that answers
429 rather than moving on, which is why the mirror is first, not a fallback.

The previous setup (`COURSIER_MIRRORS` with a versioned `.properties` file) *replaced* Central
with the mirror. The mirror syncs a few times a day, so an artifact released minutes ago could not be
resolved at all.
With the resolver-chain approach a file the mirror does not have yet comes from repo1.

Robolectric 4.18.1 already falls back to the same Google mirror in its separate runtime
downloader and retains SHA512 checks; no runtime-property change is needed here.

`sbt scripted` tests (`sge-build/src/sbt-test`) start sbt with their own global base, so they
resolve from the resolvers of each test build.

Sources:

- [Google-hosted Maven Central mirror](https://storage-download.googleapis.com/maven-central/index.html)
- [The shared action and its notes](https://github.com/kubuszok/github-actions/tree/main/setup-scala)
- [The mirror configuration it runs](https://github.com/kubuszok/github-actions/tree/main/maven-central-mirror)

Offline verification: `python3 -B .github/scripts/test-sbt-guarded.py` checks that setup-scala
installs coursier and sbt only through the shared step, after the Windows `unzip` prerequisite.
