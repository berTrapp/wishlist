import { useLoader } from '@react-three/fiber'
import { Component, useMemo, type ReactNode } from 'react'
import { Box3, Vector3, type Mesh, type Object3D } from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js'

// Modelo 3D gerado a partir da foto do produto (.glb comprimido com meshopt + webp).

/** Tamanho que o maior lado do modelo ocupa, igual ao das formas desenhadas */
const FIT = 2.7

export function GlbModel({ url }: { url: string }) {
  const gltf = useLoader(GLTFLoader, url, (loader) => {
    loader.setMeshoptDecoder(MeshoptDecoder)
  })

  // O mesmo arquivo pode aparecer em vários lugares ao mesmo tempo: cada um usa uma cópia
  const { object, scale, offset } = useMemo(() => {
    const object: Object3D = gltf.scene.clone(true)
    object.traverse((o) => {
      const m = o as Mesh
      if (m.isMesh) m.frustumCulled = false
    })
    const box = new Box3().setFromObject(object)
    const size = box.getSize(new Vector3())
    const center = box.getCenter(new Vector3())
    const scale = FIT / Math.max(size.x, size.y, size.z, 1e-6)
    return { object, scale, offset: center.multiplyScalar(-1) }
  }, [gltf])

  return (
    <group scale={scale}>
      <primitive object={object} position={offset} />
    </group>
  )
}

/** Se o arquivo não carregar, mostra o que vier em `fallback` (a forma desenhada) */
export class ModelBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}
