package sge.sbt

import multiarch.sbt.{ AndroidPlugin, JvmPackaging, NativeExtractSettings, NativeProviderPlugin, Platform }

import sbt._
import sbt.Keys._

import org.scalajs.sbtplugin.ScalaJSPlugin
import org.scalajs.sbtplugin.ScalaJSPlugin.autoImport._
import scala.scalanative.sbtplugin.ScalaNativePlugin
import scala.scalanative.sbtplugin.ScalaNativePlugin.autoImport._

/** JVM desktop platform plugin. Auto-triggers when [[SgePlugin]] is enabled.
  *
  * Provides JVM runtime config (fork for Panama FFM, java.library.path), scaladesktop source directory discovery, and JVM packaging (simple + distribution).
  *
  * Since JvmPlugin is always present in sbt, this plugin triggers for all projects with SgePlugin enabled. JVM-specific settings (fork, javaOptions) are harmless on JS/Native axis projects and get
  * overridden by their respective plugins.
  *
  * Covenant: full-port Covenant-baseline-spec-pass: 0 Covenant-baseline-loc: 134 Covenant-baseline-methods:
  * SgeAndroidPlatform,SgeBrowserPlatform,SgeDesktopJvmPlatform,SgeDesktopNativePlatform,autoImport,jvmRuntime,projectSettings,releaseCacheDir,releaseJlinkModules,releaseRoastVersion,releaseTargets,releaseUseZgc,releaseVmArgs,requires,sgeBrowserTitle,sgeJsOutputDir,trigger
  * Covenant-source-reference: SGE-original Covenant-verified: 2026-04-19
  */
object SgeDesktopJvmPlatform extends AutoPlugin {

  override def trigger  = allRequirements
  override def requires = SgePlugin

  object autoImport {
    val releaseTargets      = JvmPackaging.releaseTargets
    val releaseJlinkModules = JvmPackaging.releaseJlinkModules
    val releaseRoastVersion = JvmPackaging.releaseRoastVersion
    val releaseVmArgs       = JvmPackaging.releaseVmArgs
    val releaseUseZgc       = JvmPackaging.releaseUseZgc
    val releaseCacheDir     = JvmPackaging.releaseCacheDir
  }

  override def projectSettings: Seq[Setting[_]] = jvmRuntime ++
    SgePackaging.jvmSettings ++ SgePackaging.distSettings ++ Seq(
      libraryDependencies += "com.kubuszok" % s"sge_${scalaBinaryVersion.value}" % SgePlugin.sgeVersion,
      libraryDependencies ++= SgeExtension.jvmDeps(
        SgePlugin.autoImport.sgeExtensions.value,
        scalaBinaryVersion.value,
        SgePlugin.sgeVersion
      )
    )

  /** JVM platform settings: fork for Panama FFM, library path, scaladesktop source dir. */
  private lazy val jvmRuntime: Seq[Setting[_]] = Seq(
    Compile / unmanagedSourceDirectories ++= {
      val desktopDir = baseDirectory.value / "src" / "main" / "scaladesktop"
      if (desktopDir.exists()) Seq(desktopDir) else Seq.empty
    },
    fork := true,
    javaOptions ++= {
      val libDir   = SgePlugin.autoImport.sgeNativeLibDir.value.getAbsolutePath
      val macFlags =
        if (Platform.host.isMac)
          Seq("-XstartOnFirstThread")
        else Seq.empty
      Seq(
        s"-Djava.library.path=$libDir",
        "--enable-native-access=ALL-UNNAMED"
      ) ++ macFlags
    },
    Test / fork := true,
    Test / javaOptions ++= javaOptions.value
  )
}

/** Browser platform plugin. Auto-triggers when [[SgePlugin]] and `ScalaJSPlugin` are enabled.
  *
  * Provides Scala.js browser packaging: fullLinkJS wiring, asset manifest generation, and HTML index page creation.
  */
object SgeBrowserPlatform extends AutoPlugin {

  override def trigger  = allRequirements
  override def requires = SgeDesktopJvmPlatform && ScalaJSPlugin

  object autoImport {
    val sgeBrowserTitle = SgePackaging.sgeBrowserTitle
    val sgeJsOutputDir  = SgePackaging.sgeJsOutputDir
  }

  /** Link semantics every sge Scala.js project shares (sge's own modules and games alike): a null dereference throws java's `NullPointerException`, as on the JVM and Native, where Scala.js's default
    * treats it as undefined behaviour.
    */
  val linkerSemantics: Seq[Setting[_]] = Seq(
    scalaJSLinkerConfig ~= (_.withSemantics(_.withNullPointers(org.scalajs.linker.interface.CheckedBehavior.Compliant)))
  )

  override def projectSettings: Seq[Setting[_]] = SgePackaging.browserSettings ++ linkerSemantics ++ Seq(
    libraryDependencies += "com.kubuszok" % s"sge_sjs1_${scalaBinaryVersion.value}" % SgePlugin.sgeVersion,
    libraryDependencies ++= SgeExtension.jsDeps(
      SgePlugin.autoImport.sgeExtensions.value,
      scalaBinaryVersion.value,
      SgePlugin.sgeVersion
    ),
    scalaJSUseMainModuleInitializer := true,
    SgePackaging.sgeJsOutputDir := Def.uncached {
      val _ = (Compile / fullLinkJS).value
      (Compile / fullLinkJS / scalaJSLinkerOutputDirectory).value
    },
    // Override JVM defaults from SgeDesktopJvmPlatform (which auto-triggers on all SgePlugin projects).
    // JS projects don't use desktop-shared sources, forking, or JVM options.
    fork := false,
    Compile / unmanagedSourceDirectories :=
      (Compile / unmanagedSourceDirectories).value.filterNot(_.getPath.endsWith("scaladesktop")),
    Test / unmanagedSourceDirectories :=
      (Test / unmanagedSourceDirectories).value.filterNot(_.getPath.endsWith("scaladesktop"))
  )
}

/** Native desktop platform plugin. Auto-triggers when [[SgePlugin]] and `ScalaNativePlugin` are enabled.
  *
  * Provides NativeProviderPlugin integration (library extraction + linker flags), scaladesktop source directory discovery, and native packaging.
  */
object SgeDesktopNativePlatform extends AutoPlugin {

  override def trigger = allRequirements
  // Requiring SgeDesktopJvmPlatform (which itself requires SgePlugin) instead of
  // SgePlugin directly forces this plugin's settings to be applied AFTER the JVM
  // platform's, so the JVM-dep strip below sees the JVM artifacts it must remove.
  override def requires = SgeDesktopJvmPlatform && ScalaNativePlugin

  // scaladesktop source dir is already added by SgeDesktopJvmPlatform (which auto-triggers
  // on all SgePlugin projects). No need to add it again here.
  override def projectSettings: Seq[Setting[_]] =
    NativeProviderPlugin.projectSettings ++
      SgePackaging.nativeSettings ++ Seq(
        libraryDependencies += "com.kubuszok" % s"sge_native0.5_${scalaBinaryVersion.value}" % SgePlugin.sgeVersion,
        libraryDependencies ++= SgeExtension.nativeDeps(
          SgePlugin.autoImport.sgeExtensions.value,
          scalaBinaryVersion.value,
          SgePlugin.sgeVersion
        ),
        // SgeDesktopJvmPlatform auto-triggers on EVERY SgePlugin row (JvmPlugin is
        // always present in sbt) and adds the JVM `sge_<bin>` core + JVM extension
        // artifacts. On the Native row those are the wrong artifacts: `sge_<bin>`
        // transitively pulls pnm-provider-sge-desktop -> pnm-provider-sge-angle,
        // whose libEGL.so / libGLESv2.so collide with the native
        // sn-provider-sge-angle under multiarch 0.4.0's nativeLibExtract collision
        // gate. Strip the JVM-only com.kubuszok artifacts from the Native row (the
        // JS row does the analogous JVM-default override above).
        libraryDependencies := {
          val bin              = scalaBinaryVersion.value
          val jvmArtifactNames = SgeExtension.jvmDeps(SgePlugin.autoImport.sgeExtensions.value, bin, SgePlugin.sgeVersion).map(_.name).toSet + s"sge_$bin"
          libraryDependencies.value.filterNot(m => m.organization == "com.kubuszok" && jvmArtifactNames(m.name))
        },
        NativeExtractSettings.nativeLibSourceDir := SgePlugin.autoImport.sgeNativeLibLocalDir.value,
        // the package ships the libraries the executable was linked against: the providers' extraction directory
        SgePackaging.sgeNativeLibDirs := Def.uncached(JvmPackaging.releaseNativeLibDirs.value :+ NativeExtractSettings.nativeLibExtract.value),
        // sbt 2.0: nativeLink yields a HashedVirtualFileRef; materialize it to a
        // real File through the build's FileConverter.
        SgePackaging.sgeNativeBinary := Def.uncached {
          val conv = fileConverter.value
          conv.toPath((Compile / nativeLink).value).toFile
        },
        // NativeProviderPlugin.projectSettings above re-assigns nativeConfig, dropping the embedding
        // SgeNativeProviderPlugin set, so resources (sge's shaders among them) never reached the binary
        nativeConfig ~= SgeNativeProviderPlugin.embedResources
      ) ++ SgeNativeConfig.settings
}

/** SGE-specific Android platform plugin. Auto-triggers when [[SgePlugin]] and [[multiarch.sbt.AndroidPlugin]] are both enabled.
  *
  * Overrides the default `androidSdkCacheDir` to `<baseDirectory>/sge-deps/android-sdk` so CI workflows that pre-populate that path keep working. Provides a hook for future SGE-specific Android
  * customizations on top of the generic Android build.
  */
object SgeAndroidPlatform extends AutoPlugin {

  override def trigger  = allRequirements
  override def requires = SgePlugin && AndroidPlugin

  override def projectSettings: Seq[Setting[_]] = Seq(
    AndroidPlugin.autoImport.androidSdkCacheDir := (ThisBuild / baseDirectory).value / "sge-deps" / "android-sdk",
    libraryDependencies ++= SgeExtension.jvmDeps(
      SgePlugin.autoImport.sgeExtensions.value,
      scalaBinaryVersion.value,
      SgePlugin.sgeVersion
    )
  )
}
