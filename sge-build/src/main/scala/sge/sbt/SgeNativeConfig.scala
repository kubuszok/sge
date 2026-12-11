package sge.sbt

import java.util.Locale

import sbt._

import scala.scalanative.build.NativeConfig
import scala.scalanative.sbtplugin.ScalaNativePlugin.autoImport._

/*
 * Covenant: full-port
 * Covenant-baseline-spec-pass: 0
 * Covenant-baseline-loc: 36
 * Covenant-baseline-methods: SgeNativeConfig,configure,linkingOptions,settings,windows
 * Covenant-source-reference: SGE-original
 * Covenant-verified: 2026-12-11
 */
/** Native settings shared by the root build and the published SGE plugins. */
object SgeNativeConfig {

  private[sbt] def linkingOptions(existing: Seq[String], targetTriple: Option[String], hostOsName: String): Seq[String] = {
    // An explicit cross target wins over the build host. Only an absent target
    // uses os.name; Darwin must not accidentally match the Windows fallback.
    val windows = targetTriple match {
      // Native accepts the OS in component 2 or 1 (ARCH-VENDOR-OS-ENV
      // or ARCH-OS-ENV), with windows/win32 prefixes.
      case Some(target) => target.toLowerCase(Locale.ROOT).split('-').drop(1).take(2).exists(part => part.startsWith("windows") || part.startsWith("win32"))
      case None         => hostOsName.toLowerCase(Locale.ROOT).startsWith("windows")
    }
    // Native 0.5.13 leaves Windows zlib selection to the consuming build.
    // Keep an explicit consumer choice and every provider flag in order.
    if (windows && !existing.exists(option => option == "-lz" || option == "-lzlib")) existing :+ "-lzlib"
    else existing
  }

  private[sbt] def configure(config: NativeConfig, hostOsName: String): NativeConfig =
    config.withLinkingOptions(linkingOptions(config.linkingOptions, config.targetTriple, hostOsName))

  // Apply AFTER NativeProviderPlugin.projectSettings; transform its config
  // rather than replacing provider paths, flags or resource embedding.
  val settings: Seq[Setting[_]] = Seq(
    nativeConfig ~= (config => configure(config, System.getProperty("os.name", "")))
  )
}
