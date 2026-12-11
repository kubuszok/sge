package sge.sbt

import scala.scalanative.build.NativeConfig

class SgeNativeConfigSuite extends munit.FunSuite {

  test("Windows host selects zlib only when the target is absent") {
    assertEquals(SgeNativeConfig.linkingOptions(Seq.empty, None, "Windows 11"), Seq("-lzlib"))
    assertEquals(SgeNativeConfig.linkingOptions(Seq.empty, None, "Darwin"), Seq.empty[String])
    assertEquals(SgeNativeConfig.linkingOptions(Seq.empty, None, "Linux"), Seq.empty[String])
  }

  test("explicit Windows targets select zlib on a non-Windows host") {
    Seq("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc", "x86_64-windows-msvc", "i686-pc-win32").foreach { target =>
      assertEquals(SgeNativeConfig.linkingOptions(Seq.empty, Some(target), "Mac OS X"), Seq("-lzlib"))
    }
  }

  test("explicit non-Windows targets override a Windows host") {
    Seq("x86_64-unknown-linux-gnu", "aarch64-apple-darwin", "aarch64-unknown-linux-android", "").foreach { target =>
      assertEquals(SgeNativeConfig.linkingOptions(Seq.empty, Some(target), "Windows 11"), Seq.empty[String])
    }
  }

  test("provider flags retain their order and repeated application is idempotent") {
    val provider = Seq("-LC:/native-libs", "C:/native-libs/sge_native_ops.lib", "-Wl,--as-needed")
    val once     = SgeNativeConfig.linkingOptions(provider, None, "Windows 11")
    assertEquals(once, provider :+ "-lzlib")
    assertEquals(SgeNativeConfig.linkingOptions(once, None, "Windows 11"), once)
    assertEquals(SgeNativeConfig.linkingOptions(provider, Some("aarch64-apple-darwin"), "Windows 11"), provider)
  }

  test("explicit z or zlib selection is preserved without adding another library") {
    Seq("-lz", "-lzlib").foreach { library =>
      val existing = Seq("-LC:/zlib", library, "-lsge_native_ops")
      assertEquals(SgeNativeConfig.linkingOptions(existing, None, "Windows 11"), existing)
    }
  }

  test("config transformation preserves provider flags and resource embedding") {
    val provider = Seq("-LC:/native-libs", "-lsge_native_ops")
    val embedded = SgeNativeProviderPlugin.embedResources(NativeConfig.empty.withLinkingOptions(provider))
    val result   = SgeNativeConfig.configure(embedded, "Windows 11")
    assertEquals(result.linkingOptions, provider :+ "-lzlib")
    assertEquals(result.embedResources, embedded.embedResources)
    assert(result.embedResources)
    assertEquals(result.resourceIncludePatterns, embedded.resourceIncludePatterns)
    assert(result.resourceIncludePatterns.contains("**.glsl"))
    val repeated = SgeNativeConfig.configure(result, "Windows 11")
    assertEquals(repeated.linkingOptions, result.linkingOptions)
    assertEquals(repeated.resourceIncludePatterns, result.resourceIncludePatterns)
  }
}
