package sge
package graphics
package g3d
package loader

import hearth.kindlings.ubjsonderivation.internal.runtime.UBJsonDerivationUtils
import sge.utils.{ UBJsonCodec, given }

class G3dModelUbjsonTest extends munit.FunSuite {

  test("a binary mesh part reads the G3D type field") {
    // UBJSON for {"id":"p","type":"TRIANGLES","indices":[]}.
    val bytes = Array[Byte](
      123, 105, 2, 105, 100, 83, 105, 1, 112, 105, 4, 116, 121, 112, 101, 83, 105, 9, 84, 82, 73, 65, 78, 71, 76, 69, 83, 105, 7, 105, 110, 100, 105, 99, 101, 115, 91, 93, 125
    )
    val part = UBJsonDerivationUtils.readFromBytes[G3dMeshPartJson](bytes)(UBJsonCodec.derived[G3dMeshPartJson])

    assertEquals(part, G3dMeshPartJson("p", "TRIANGLES", Nil))
  }

  test("a binary texture reads the G3D type field") {
    // UBJSON for {"id":"t","filename":"a.png","type":"DIFFUSE"}.
    val bytes = Array[Byte](
      123, 105, 2, 105, 100, 83, 105, 1, 116, 105, 8, 102, 105, 108, 101, 110, 97, 109, 101, 83, 105, 5, 97, 46, 112, 110, 103, 105, 4, 116, 121, 112, 101, 83, 105, 7, 68, 73, 70, 70, 85, 83, 69, 125
    )
    val texture = UBJsonDerivationUtils.readFromBytes[G3dTextureJson](bytes)(UBJsonCodec.derived[G3dTextureJson])

    assertEquals(texture, G3dTextureJson("t", "a.png", tpe = "DIFFUSE"))
  }
}
