package sge
package smoke

/** Waits without blocking rendering for the first gravity sample, then preserves the strict sensor result. */
private[smoke] final class FirstAccelerometerSample(maxWaitMillis: Long) {

  private var completed: Boolean = false

  def isComplete: Boolean = completed

  def cancel(): Unit = completed = true

  def poll(elapsedMillis: Long, available: Boolean, x: Float, y: Float, z: Float): Option[Either[String, Double]] =
    if (completed) None
    else if (!available) finish(Left("Accelerometer not available"))
    else {
      val magnitude = Math.sqrt((x * x + y * y + z * z).toDouble)
      if (magnitude < 0.1 && elapsedMillis < maxWaitMillis) None
      else if (magnitude < 0.1)
        finish(Left(s"Accelerometer magnitude too low: $magnitude (acc=$x,$y,$z)"))
      else finish(Right(magnitude))
    }

  private def finish(result: Either[String, Double]): Option[Either[String, Double]] = {
    completed = true
    Some(result)
  }
}
