package sge
package smoke

class FirstAccelerometerSampleSuite extends munit.FunSuite {

  test("a delayed first sample does not fail at frame five and reports only once") {
    val sample = new FirstAccelerometerSample(2000L)
    assert(sample.poll(80L, true, 0f, 0f, 0f).isEmpty)
    assert(!sample.isComplete)
    assert(sample.poll(250L, true, 0f, 9.80665f, 0f).exists(_.isRight))
    assert(sample.isComplete)
    assert(sample.poll(300L, true, 0f, 9.80665f, 0f).isEmpty)
  }

  test("a backend that never delivers a sample still fails at the bounded deadline") {
    val sample = new FirstAccelerometerSample(2000L)
    assert(sample.poll(1999L, true, 0f, 0f, 0f).isEmpty)
    val result = sample.poll(2000L, true, 0f, 0f, 0f)
    assert(result.exists(_.swap.toOption.exists(_.startsWith("Accelerometer magnitude too low: 0.0"))))
    assert(sample.isComplete)
    assert(sample.poll(3000L, true, 5f, 3f, 8f).isEmpty)
  }

  test("a missing accelerometer remains a failure without waiting") {
    val sample = new FirstAccelerometerSample(2000L)
    assert(sample.poll(80L, false, 0f, 0f, 0f).contains(Left("Accelerometer not available")))
    assert(sample.isComplete)
  }
}
