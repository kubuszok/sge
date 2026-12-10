package sge
package android

private[android] object AndroidSensorBaseline {

  val command: String = "sensor set acceleration 0:9.80665:0"

  def launch[A](inject: String => Boolean)(start: => A): Either[String, A] =
    if (inject(command)) Right(start)
    else Left("Could not set the emulator accelerometer baseline before launching the smoke APK")
}
