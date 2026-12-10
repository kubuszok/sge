package sge
package android

class AndroidSensorBaselineSuite extends munit.FunSuite {

  test("the known accelerometer baseline is set before launching the APK") {
    val calls  = scala.collection.mutable.ListBuffer.empty[String]
    val result = AndroidSensorBaseline.launch { command =>
      calls += command
      true
    } {
      calls += "launch"
      42
    }
    assertEquals(result, Right(42))
    assertEquals(calls.toList, List("sensor set acceleration 0:9.80665:0", "launch"))
  }

  test("an unavailable emulator baseline fails before the APK can launch") {
    var launched = false
    val result   = AndroidSensorBaseline.launch(_ => false) {
      launched = true
    }
    assert(result.isLeft)
    assert(!launched)
  }
}
