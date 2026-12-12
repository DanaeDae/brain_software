import {
  ACESFilmicToneMapping, CanvasTexture, CatmullRomCurve3, Color, CylinderGeometry,
  DirectionalLight, DoubleSide, Group, HemisphereLight, LatheGeometry, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  OrthographicCamera, Raycaster, RepeatWrapping, Scene, SphereGeometry,
  TorusGeometry, TubeGeometry, Vector2, Vector3, WebGLRenderer,
  type BufferGeometry, type Material,
} from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { ParametricGeometry } from 'three/addons/geometries/ParametricGeometry.js'
import { eegElectrodes, eegReferencePoints, type EegChannelCount, type EegElectrodeName, type ElectrodePresentation, type ElectrodeTone } from '../../../data/eegElectrodes'
import { electrodeMapSize } from './eegElectrodeMapLayout'

type ReferenceName = typeof eegReferencePoints[number]['name']
export type ElectrodeName = EegElectrodeName | ReferenceName
export type ProjectedElectrode = { name: ElectrodeName; x: number; y: number; depth: number }

const capRadius = 301
const crownHeight = 0.93
const capOffset = 0.015
const up = new Vector3(0, 1, 0)
const defaultView = new Vector3(0.62, 4.85, -2.5)
// Approach the pole from the back so the nose points up in the planar comparison.
const topView = new Vector3(0, 5, 0.0001)

function crownProfile(x: number, z: number) {
  return 1 - 0.10 * z + 0.05 * z * z - 0.05 * x * x
}

function capSurfaceY(x: number, z: number) {
  x /= 1 + capOffset
  z /= 1 + capOffset
  return (crownHeight * crownProfile(x, z) + capOffset) * Math.sqrt(Math.max(0, 1 - x * x - z * z))
}

function fabricTexture() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 64
  const ctx = canvas.getContext('2d')!
  const weave = ctx.createImageData(64, 64)
  for (let y = 0; y < 64; y++) {
    for (let x = 0; x < 64; x++) {
      const i = (y * 64 + x) * 4
      const yarn = (x >> 2) % 2 === (y >> 2) % 2 ? x : y
      const value = 128 + Math.sin(yarn * Math.PI / 2) * 21
      weave.data.set([value, value, value, 255], i)
    }
  }
  ctx.putImageData(weave, 0, 0)
  const texture = new CanvasTexture(canvas)
  texture.wrapS = texture.wrapT = RepeatWrapping
  texture.repeat.set(9, 5)
  texture.anisotropy = 4
  return texture
}

function capEdge(azimuth: number) {
  const front = (1 + Math.cos(azimuth)) / 2
  const temple = Math.exp(-((Math.acos(Math.cos(azimuth)) - 1.12) ** 2) / 0.11)
  return 1.82 - 0.51 * front ** 4 + 0.22 * temple
}

function headPoint(theta: number, azimuth: number, target: Vector3, shellOffset = 0) {
  const r = Math.sin(theta)
  const height = Math.cos(theta)
  const x = r * Math.sin(azimuth)
  const z = -r * Math.cos(azimuth)
  const profile = crownProfile(x, z)
  if (height >= 0) {
    target.set(x * (1 + shellOffset), height * (crownHeight * profile + shellOffset), z * (1 + shellOffset))
    return
  }

  const lower = -height
  const angle = Math.acos(Math.cos(azimuth))
  const bump = (center: number, width: number) => Math.exp(-(((lower - center) / width) ** 2))
  const across = (center: number, width: number) => Math.exp(-(((angle - center) / width) ** 2))
  // The nose, eye sockets, cheeks and chin are sculpted into the head surface.
  const nose = across(0, 0.14) * (0.075 * bump(0.22, 0.18) + 0.145 * bump(0.43, 0.135))
  const nostrils = 0.026 * across(0.12, 0.055) * bump(0.50, 0.08)
  const brow = 0.042 * across(0.34, 0.23) * bump(0.13, 0.085)
  const orbit = 0.058 * across(0.33, 0.15) * bump(0.26, 0.12)
  const cheek = 0.06 * across(0.55, 0.21) * bump(0.45, 0.18)
  const lips = 0.064 * across(0, 0.23) * (bump(0.66, 0.035) + 0.8 * bump(0.72, 0.041))
  const chin = 0.10 * across(0, 0.42) * bump(0.87, 0.15)
  const facialDepth = nose + nostrils + brow - orbit + cheek + lips + chin
  target.set(
    x * (1 - 0.27 * lower * lower + shellOffset),
    -(crownHeight * profile + shellOffset) * lower - 0.17 * lower * lower,
    z * (1 - 0.12 * lower * lower + shellOffset) - facialDepth - 0.12 * lower * lower,
  )
}

const earShape = {
  x: 0.985, y: -0.235, z: 0.067,
  depth: 0.123, height: 0.31, width: 0.185, taper: 0.04, tiltX: 0.036, tiltZ: -0.055,
}

function earSurfaceY(x: number, z: number) {
  // Intersect the vertical line through the diagram's electrode center with the ear mesh.
  const inside = (height: number) => {
    const depth = (Math.abs(x) - earShape.x - earShape.tiltX * height) / earShape.depth
    const width = (z - earShape.z - earShape.tiltZ * height) / (earShape.width + earShape.taper * height)
    return depth * depth + height * height + width * width <= 1
  }
  for (let i = 0; i <= 48; i++) {
    let lower = 1 - i / 24
    if (!inside(lower)) continue
    let upper = Math.min(1, lower + 1 / 24)
    for (let refinement = 0; refinement < 8; refinement++) {
      const middle = (lower + upper) / 2
      if (inside(middle)) lower = middle
      else upper = middle
    }
    return earShape.y + earShape.height * lower
  }
  return earShape.y
}

function makeCap(scene: Scene) {
  const headMaterial = new MeshStandardMaterial({ color: 0xd8d7ce, roughness: 0.92 })
  const head = new Mesh(new ParametricGeometry((u, v, out) =>
    headPoint(0.0001 + v * (Math.PI - 0.0002), u * Math.PI * 2, out), 144, 92), headMaterial)
  const neck = new Mesh(new CylinderGeometry(0.32, 0.42, 0.48, 64), headMaterial)
  neck.position.set(0, -1.14, 0.145)
  scene.add(head, neck)

  const fabric = fabricTexture()
  const cap = new Mesh(new ParametricGeometry((u, v, out) => {
    const azimuth = u * Math.PI * 2
    headPoint(0.0001 + v * capEdge(azimuth), azimuth, out, capOffset)
  }, 112, 52), new MeshStandardMaterial({ color: 0x21262b, roughness: 0.94, bumpMap: fabric, bumpScale: 0.0038 }))
  scene.add(cap)

  const binding = new MeshStandardMaterial({ color: 0x171b1e, roughness: 0.9 })
  const stitching = new MeshStandardMaterial({ color: 0x373e43, roughness: 0.96 })
  function line(samples: Vector3[], radius: number, material: MeshStandardMaterial, closed = false) {
    const mesh = new Mesh(new TubeGeometry(new CatmullRomCurve3(samples, closed), samples.length * 2, radius, 8, closed), material)
    scene.add(mesh)
    return mesh
  }
  const edge = Array.from({ length: 100 }, (_, i) => {
    const angle = i / 100 * Math.PI * 2
    const point = new Vector3()
    headPoint(capEdge(angle), angle, point, capOffset + 0.003)
    return point
  })
  const rim = line(edge, 0.019, binding, true)
  for (const inset of [0.026, 0.046]) {
    line(Array.from({ length: 100 }, (_, i) => {
      const angle = i / 100 * Math.PI * 2
      const point = new Vector3()
      headPoint(capEdge(angle) - inset, angle, point, capOffset + 0.004)
      return point
    }), 0.0025, stitching, true)
  }

  for (const x of [-0.43, 0.43]) {
    line(Array.from({ length: 35 }, (_, i) => {
      const z = -0.86 + 1.72 * i / 34
      return new Vector3(x, capSurfaceY(x, z) + 0.002, z)
    }), 0.004, stitching)
  }

  // Follow the same head surface so the fabric strap meets the temple and jaw.
  const strapPath = (u: number, v: number, out: Vector3, padding = 0) => {
    const azimuth = (u * 2 - 1) * 1.27
    const theta = 1.81 + 0.84 * Math.cos(azimuth / 1.27 * Math.PI / 2)
    headPoint(theta + (v - 0.5) * (0.085 + padding), azimuth, out, 0.028 + padding)
  }
  const strap = new Mesh(new ParametricGeometry(strapPath, 80, 12), new MeshStandardMaterial({
    color: 0x202428, roughness: 0.92, bumpMap: fabric, bumpScale: 0.003, side: DoubleSide,
  }))
  scene.add(strap)
  const chinPad = new Mesh(new ParametricGeometry((u, v, out) => strapPath(0.25 + 0.50 * u, v, out, 0.014), 40, 10),
    new MeshStandardMaterial({ color: 0x34393d, roughness: 0.94, side: DoubleSide }))
  scene.add(chinPad)

  const occluders: Mesh[] = [head, cap, rim, neck, strap, chinPad]
  const earInner = new MeshStandardMaterial({ color: 0xb7b6ae, roughness: 0.96 })
  for (const sign of [-1, 1]) {
    const earGeometry = new SphereGeometry(1, 42, 30)
    const positions = earGeometry.attributes.position!
    for (let i = 0; i < positions.count; i++) {
      const x = positions.getX(i)
      const y = positions.getY(i)
      const z = positions.getZ(i)
      positions.setXYZ(i,
        sign * (earShape.x + earShape.tiltX * y) + x * earShape.depth,
        earShape.y + earShape.height * y,
        earShape.z + z * (earShape.width + earShape.taper * y) + earShape.tiltZ * y,
      )
    }
    earGeometry.computeVertexNormals()
    const ear = new Mesh(earGeometry, headMaterial)
    scene.add(ear)
    const concha = new Mesh(new SphereGeometry(1, 24, 16), earInner)
    concha.position.set(sign * 1.088, -0.22, 0.05)
    concha.scale.set(0.029, 0.137, 0.079)
    scene.add(concha)
    occluders.push(ear, concha)
    const helix = Array.from({ length: 32 }, (_, i) => {
      const angle = -0.75 + i / 31 * 4.9
      return new Vector3(sign * (1.08 + 0.021 * Math.sin(angle)), -0.205 + 0.21 * Math.sin(angle),
        0.067 + 0.125 * Math.cos(angle) - 0.034 * Math.sin(angle))
    })
    line(helix, 0.017, headMaterial)
  }

  return occluders
}

function makeContacts(scene: Scene, selectedColor: Color) {
  const seatGeometry = new LatheGeometry([
    [0.056, -0.020], [0.065, -0.008], [0.064, 0.003], [0.054, 0.009],
    [0.046, 0.019], [0.046, 0.026],
  ].map(([radius, y]) => new Vector2(radius, y)), 48)
  const collarGeometry = new LatheGeometry([
    [0.048, 0.006], [0.050, 0.013], [0.048, 0.021], [0.042, 0.024], [0.041, 0.059],
    [0.038, 0.068], [0.030, 0.069], [0.025, 0.063], [0.023, 0.044], [0.023, 0.034],
  ].map(([radius, y]) => new Vector2(radius, y)), 80)
  const vertices = collarGeometry.attributes.position!
  for (let i = 0; i < vertices.count; i++) {
    const x = vertices.getX(i)
    const y = vertices.getY(i)
    const z = vertices.getZ(i)
    const radius = Math.hypot(x, z)
    if (y < 0.022 || radius < 0.037) continue
    const groove = 1 + 0.071 * Math.cos(16 * Math.atan2(x, z))
    vertices.setXYZ(i, x * groove, y, z * groove)
  }
  collarGeometry.computeVertexNormals()
  const faceGeometry = new CylinderGeometry(0.024, 0.024, 0.009, 32)
  const outlineGeometry = new TorusGeometry(0.067, 0.0045, 8, 40)
  const seatMaterial = new MeshStandardMaterial({ color: 0x474d51, roughness: 0.88 })
  const collarMaterial = new MeshStandardMaterial({ color: 0xabb2b3, roughness: 0.55, metalness: 0.12 })
  const outlineMaterial = new MeshBasicMaterial({ color: selectedColor, toneMapped: false })

  return [...eegElectrodes, ...eegReferencePoints].map(point => {
    const reference = 'role' in point
    const x = (point.x - 410) / capRadius
    const z = (point.y - 391) / capRadius
    const y = reference ? earSurfaceY(x, z) : capSurfaceY(x, z)
    const step = 0.001
    const normal = reference
      ? new Vector3(Math.sign(x) * 0.67, 0.74, point.name === 'M2' ? 0.27 : 0).normalize()
      : new Vector3(
          (capSurfaceY(x - step, z) - capSurfaceY(x + step, z)) / (2 * step),
          1,
          (capSurfaceY(x, z - step) - capSurfaceY(x, z + step)) / (2 * step),
        ).normalize()
    const group = new Group()
    group.position.set(x, y, z)
    group.quaternion.setFromUnitVectors(up, normal)
    if (reference) group.scale.setScalar(0.68)
    const seat = new Mesh(seatGeometry, seatMaterial)
    const collar = new Mesh(collarGeometry, collarMaterial)
    const face = new Mesh(faceGeometry, new MeshStandardMaterial({ roughness: 0.67 }))
    face.position.y = 0.039
    const outline = new Mesh(outlineGeometry, outlineMaterial)
    outline.rotation.x = Math.PI / 2
    outline.position.y = -0.001
    outline.visible = false
    group.add(seat, collar, face, outline)
    scene.add(group)
    return { name: point.name, reference, group, normal, face, outline, anchor: new Vector3(x, y + 0.085, z) }
  })
}

function disposeScene(scene: Scene) {
  const geometries = new Set<BufferGeometry>()
  const materials = new Set<Material>()
  const textures = new Set<CanvasTexture>()
  scene.traverse(object => {
    if (!(object instanceof Mesh)) return
    geometries.add(object.geometry)
    const material = object.material as MeshStandardMaterial
    materials.add(material)
    if (material.map instanceof CanvasTexture) textures.add(material.map)
    if (material.bumpMap instanceof CanvasTexture) textures.add(material.bumpMap)
  })
  for (const geometry of geometries) geometry.dispose()
  for (const material of materials) material.dispose()
  for (const texture of textures) texture.dispose()
}

export function createElectrodeScene(
  host: HTMLElement,
  onFrame: (points: ProjectedElectrode[]) => void,
  onLost: () => void,
  matchPlanarScale = false,
) {
  const scene = new Scene()
  const styles = getComputedStyle(host)
  const color = (name: string) => new Color(styles.getPropertyValue(name).trim())
  const tones: Record<ElectrodeTone, Color> = {
    neutral: new Color(0x363e43),
    blue: color('--eeg-color-primary'),
    yellow: color('--eeg-color-warning').lerp(color('--eeg-color-warning-bg'), 0.45),
    red: color('--eeg-color-error'),
  }
  scene.add(new HemisphereLight(0xf4f6fa, 0xa5a5a1, 1.62))
  for (const [x, y, z, intensity, tint] of [
    [-3, 5, -4, 2.55, 0xfff5e7], [4, 1, -1, 0.86, 0xe9f2ff], [1, 3, 4, 2.05, 0xd5e4f7],
  ] as const) {
    const light = new DirectionalLight(tint, intensity)
    light.position.set(x, y, z)
    scene.add(light)
  }

  const occluders = makeCap(scene)
  const contacts = makeContacts(scene, color('--eeg-color-primary'))
  let renderer: WebGLRenderer
  try {
    renderer = new WebGLRenderer({ antialias: true, alpha: true })
  } catch (error) {
    disposeScene(scene)
    throw error
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.16
  renderer.domElement.setAttribute('aria-hidden', 'true')
  host.append(renderer.domElement)

  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.1, 20)
  const controls = new OrbitControls(camera, renderer.domElement)
  controls.target.y = 0.12
  controls.enablePan = false
  controls.maxPolarAngle = Math.PI * 0.46
  controls.minZoom = 0.86
  controls.maxZoom = 2
  controls.rotateSpeed = 0.82
  controls.enableDamping = true
  controls.dampingFactor = 0.22

  const raycaster = new Raycaster()
  const pointOnScreen = new Vector3()
  const cursor = new Vector2()
  const viewDirection = new Vector3()
  let width = 0
  let height = 0
  let frame: number | undefined
  function schedule() {
    frame ??= requestAnimationFrame(render)
  }
  function render() {
    frame = undefined
    if (!width || !height) return
    controls.update()
    renderer.render(scene, camera)
    camera.getWorldDirection(viewDirection).negate()

    const projected: ProjectedElectrode[] = []
    for (const contact of contacts) {
      if (!contact.group.visible || contact.normal.dot(viewDirection) < 0.07) continue
      pointOnScreen.copy(contact.anchor).project(camera)
      if (Math.abs(pointOnScreen.x) >= 1 || Math.abs(pointOnScreen.y) >= 1) continue
      cursor.set(pointOnScreen.x, pointOnScreen.y)
      raycaster.setFromCamera(cursor, camera)
      raycaster.far = raycaster.ray.origin.distanceTo(contact.anchor) - 0.012
      if (raycaster.intersectObjects(occluders, false).length) continue
      projected.push({
        name: contact.name,
        x: (pointOnScreen.x + 1) * width / 2,
        y: (1 - pointOnScreen.y) * height / 2,
        depth: pointOnScreen.z,
      })
    }
    onFrame(projected)
  }

  function setView(view: 'default' | 'top') {
    controls.enableDamping = false
    controls.reset()
    camera.position.copy(view === 'top' ? topView : defaultView)
    camera.zoom = 1
    camera.updateProjectionMatrix()
    controls.update()
    controls.enableDamping = true
    schedule()
  }
  // Save a valid camera position before allowing preset changes.
  camera.position.copy(defaultView)
  controls.update()
  controls.saveState()
  controls.addEventListener('change', schedule)

  const resize = new ResizeObserver(([entry]) => {
    if (!entry) return
    width = entry.contentRect.width
    height = entry.contentRect.height
    if (!width || !height) return
    // Match the cap diameter to the SVG's fitted head outline in the same viewport.
    const pixelsPerUnit = matchPlanarScale
      ? Math.min(width / electrodeMapSize.width, height / electrodeMapSize.height)
        * electrodeMapSize.headDiameter / (2 * (1 + capOffset))
      : Math.min(width, height) / 2.6
    camera.right = width / (2 * pixelsPerUnit)
    camera.left = -camera.right
    camera.top = height / (2 * pixelsPerUnit)
    camera.bottom = -camera.top
    camera.updateProjectionMatrix()
    renderer.setSize(width, height, false)
    schedule()
  })
  resize.observe(host)
  function contextLost(event: Event) {
    event.preventDefault()
    onLost()
  }
  renderer.domElement.addEventListener('webglcontextlost', contextLost)

  return {
    setView,
    update(channels: EegChannelCount, presentation?: ElectrodePresentation, selected?: ElectrodeName) {
      contacts.forEach((contact, index) => {
        contact.group.visible = contact.reference || index < channels
        const tone = contact.reference ? 'neutral' : presentation?.[contact.name as EegElectrodeName]?.tone ?? 'neutral'
        contact.face.material.color.copy(tones[tone])
        contact.outline.visible = contact.name === selected
      })
      schedule()
    },
    dispose() {
      if (frame !== undefined) cancelAnimationFrame(frame)
      resize.disconnect()
      controls.removeEventListener('change', schedule)
      controls.dispose()
      renderer.domElement.removeEventListener('webglcontextlost', contextLost)
      disposeScene(scene)
      renderer.dispose()
      renderer.forceContextLoss()
      renderer.domElement.remove()
    },
  }
}
