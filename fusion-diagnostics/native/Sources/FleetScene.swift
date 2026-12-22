import SwiftUI
import SceneKit

// Input is axisymmetric R,Z in metres. The open sector and shared probe
// meridian are display choices, not measurements of toroidal placement.
struct FleetScene: View {
    let lang: AppLanguage
    let wall: [[Double]]
    let vessels: [[[Double]]]
    let coils: [[[Double]]]
    let probes: [[Double]]
    let loops: [[Double]]
    let selected: [Double]
    let boundary: [[Double]]

    init(
        lang: AppLanguage,
        wall: [[Double]],
        vessels: [[[Double]]] = [],
        coils: [[[Double]]],
        probes: [[Double]],
        loops: [[Double]],
        selected: [Double],
        boundary: [[Double]]
    ) {
        self.lang = lang
        self.wall = wall
        self.vessels = vessels
        self.coils = coils
        self.probes = probes
        self.loops = loops
        self.selected = selected
        self.boundary = boundary
    }

    var body: some View {
        FleetViewport(input: self)
            .background(Color(red: 0.047, green: 0.125, blue: 0.208))
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .help(lang.t("Drag to rotate · Scroll to zoom · Double-click to reset. Probes share a reference plane.",
                         "拖动旋转 · 滚动缩放 · 双击复位。探针统一显示在参考截面。",
                         "ドラッグで回転 · スクロールで拡大 · ダブルクリックでリセット。プローブは同一の参照面に表示します。",
                         "드래그 회전 · 스크롤 확대 · 이중 클릭 초기화. 탐침은 같은 기준면에 표시됩니다."))
    }
}

private struct FleetViewport: NSViewRepresentable {
    let input: FleetScene
    func makeNSView(context: Context) -> FleetCanvas { FleetCanvas(frame: .zero) }
    func updateNSView(_ v: FleetCanvas, context: Context) { v.refresh(input) }
}

private typealias Section = [[Double]]
private typealias Point3 = SCNVector3
private func fColor(_ n: Int) -> NSColor {
    NSColor(srgbRed: CGFloat(n >> 16) / 255, green: CGFloat((n >> 8) & 255) / 255, blue: CGFloat(n & 255) / 255, alpha: 1)
}
private func validPoint(_ p: [Double]) -> Bool {
    p.count >= 2 && p[0].isFinite && p[1].isFinite && p[0] >= 0
}
private func place(_ p: [Double], _ a: Double) -> Point3 {
    Point3(p[0] * cos(a), p[1], p[0] * sin(a))
}

// Batch geometry of one material into one draw call, including dense filament coils
// (e.g., MAST-U 1,352 coils, VEST 530 coils) and dense probe arrays (ITER 795 probes).
private struct FleetBatch {
    var vertices = [Point3]()
    var indices = [Int32]()
    mutating func line(_ path: [Point3], closed: Bool = false) {
        guard path.count > 1 else { return }
        let start = Int32(vertices.count)
        vertices.append(contentsOf: path)
        for i in 1..<path.count {
            let b = start + Int32(i)
            indices.append(b - 1); indices.append(b)
        }
        if closed { indices.append(Int32(vertices.count - 1)); indices.append(start) }
    }
    mutating func face(_ p: [Point3]) {
        guard p.count >= 3 else { return }
        let start = Int32(vertices.count)
        vertices.append(contentsOf: p)
        for i in 2..<p.count {
            indices.append(start); indices.append(start + Int32(i - 1)); indices.append(start + Int32(i))
        }
    }
    func render(_ parent: SCNNode, _ rgb: Int, _ type: SCNGeometryPrimitiveType = .line, _ alpha: CGFloat = 1) {
        guard !indices.isEmpty else { return }
        let shape = SCNGeometry(sources: [SCNGeometrySource(vertices: vertices)],
                                elements: [SCNGeometryElement(indices: indices, primitiveType: type)])
        let m = SCNMaterial()
        m.lightingModel = .constant
        m.diffuse.contents = fColor(rgb)
        m.isDoubleSided = true
        m.transparency = alpha
        m.writesToDepthBuffer = alpha >= 1
        shape.materials = [m]
        let n = SCNNode(geometry: shape)
        n.renderingOrder = alpha == 1 ? 0 : 1
        parent.addChildNode(n)
    }
}

private final class FleetCanvas: SCNView {
    private let cameraNode = SCNNode(), frameNode = SCNNode(), channelNode = SCNNode(), focusNode = SCNNode(), edgeNode = SCNNode()
    private let cut = 0.36
    private var angles: [Double] { (0...84).map { .pi - cut + (.pi + 2 * cut) * Double($0) / 84 } }
    private var yaw = 0.07, pitch = 0.43, zoom = 1.0
    private var sizeR = 1.0, midZ = 0.0, halfZ = 1.0
    private var anchor = NSPoint.zero
    private var last: FleetScene?

    private func setCamera() {
        guard bounds.width > 1, bounds.height > 1, let camera = cameraNode.camera else { return }
        let dist = 8 * max(halfZ, sizeR)
        SCNTransaction.begin(); SCNTransaction.disableActions = true
        cameraNode.position = Point3(dist * sin(yaw) * cos(pitch), midZ + dist * sin(pitch), dist * cos(yaw) * cos(pitch) - sizeR * 0.21)
        cameraNode.look(at: Point3(0, midZ, -sizeR * 0.21))
        camera.orthographicScale = 1.105 * max(halfZ * 0.91 + 0.35 * sizeR, sizeR * bounds.height / bounds.width) / zoom
        camera.zNear = dist * 0.01; camera.zFar = dist * 3
        SCNTransaction.commit()
        needsDisplay = true
    }

    override func layout() { super.layout(); setCamera() }
    override func mouseDown(with event: NSEvent) {
        anchor = event.locationInWindow
        if event.clickCount == 2 { yaw = 0.07; pitch = 0.43; zoom = 1; setCamera() }
    }
    override func mouseDragged(with event: NSEvent) {
        let p = event.locationInWindow
        yaw -= (p.x - anchor.x) * 0.009
        pitch = min(1.51, max(-1.51, pitch - (p.y - anchor.y) * 0.009))
        anchor = p; setCamera()
    }
    private func scale(_ x: Double) { zoom = max(0.4, min(7, zoom * x)); setCamera() }
    override func scrollWheel(with event: NSEvent) { scale(exp(event.scrollingDeltaY * (event.hasPreciseScrollingDeltas ? 0.005 : 0.045))) }
    override func magnify(with event: NSEvent) { scale(1 + event.magnification) }

    func refresh(_ data: FleetScene) {
        if scene == nil {
            let world = SCNScene(), cam = SCNCamera()
            backgroundColor = fColor(0x0c2035)
            world.background.contents = backgroundColor
            antialiasingMode = .multisampling4X
            cam.usesOrthographicProjection = true
            cameraNode.camera = cam
            for n in [cameraNode, frameNode, channelNode, edgeNode, focusNode] { world.rootNode.addChildNode(n) }
            scene = world; pointOfView = cameraNode
        }
        let modelChanged = last?.wall != data.wall || last?.coils != data.coils || last?.vessels != data.vessels
        let sensorsChanged = modelChanged || last?.probes != data.probes || last?.loops != data.loops
        SCNTransaction.begin(); SCNTransaction.disableActions = true
        if modelChanged {
            let all = (data.wall + data.vessels.flatMap { $0 } + data.coils.flatMap { $0 } + data.probes + data.loops).filter(validPoint)
            sizeR = max(0.01, all.map { $0[0] }.max() ?? 1)
            let z = all.map { $0[1] }, bottom = z.min() ?? -1, top = z.max() ?? 1
            midZ = (bottom + top) / 2; halfZ = max(0.01, (top - bottom) / 2)
            frameNode.childNodes.forEach { $0.removeFromParentNode() }
            scaffold(data)
            zoom = 1; yaw = 0.07; pitch = 0.43
        }
        if sensorsChanged {
            channelNode.childNodes.forEach { $0.removeFromParentNode() }
            showChannels(data)
        }
        if modelChanged || last?.boundary != data.boundary {
            edgeNode.childNodes.forEach { $0.removeFromParentNode() }
            showEdge(data.boundary)
        }
        if sensorsChanged || last?.selected != data.selected {
            focusNode.childNodes.forEach { $0.removeFromParentNode() }
            if validPoint(data.selected) {
                let torus = SCNTorus(ringRadius: sizeR * 0.044, pipeRadius: sizeR * 0.007)
                let mat = SCNMaterial()
                mat.lightingModel = .constant; mat.diffuse.contents = NSColor.white
                mat.readsFromDepthBuffer = false; mat.writesToDepthBuffer = false
                torus.materials = [mat]
                let halo = SCNNode(geometry: torus)
                halo.eulerAngles.x = .pi / 2; halo.renderingOrder = 5
                focusNode.constraints = [SCNBillboardConstraint()]
                focusNode.position = place(data.selected, cut)
                focusNode.addChildNode(halo)
            }
        }
        last = data
        SCNTransaction.commit()
        if modelChanged { setCamera() }
        needsDisplay = true
    }

    private func scaffold(_ data: FleetScene) {
        let a = angles
        var ribs = FleetBatch(), ends = FleetBatch(), vesLines = FleetBatch(), arcs = FleetBatch()
        let contour = data.wall.filter(validPoint)
        for i in stride(from: 0, through: 84, by: 7) {
            let path = contour.map { place($0, a[i]) }
            if i == 0 || i == 84 { ends.line(path, closed: true) }
            else { ribs.line(path, closed: true) }
        }
        for i in stride(from: 0, to: contour.count, by: max(1, contour.count / 12)) {
            let p = contour[i]; ribs.line(a.map { place(p, $0) })
        }
        ribs.render(frameNode, 0x335672)
        ends.render(frameNode, 0x98cbe3)

        // Outer vacuum vessel shells
        for v in data.vessels {
            let vc = v.filter(validPoint)
            guard vc.count >= 3 else { continue }
            for angle in [a[0], a[84]] { vesLines.line(vc.map { place($0, angle) }, closed: true) }
            for i in stride(from: 0, to: vc.count, by: max(1, vc.count / 8)) {
                vesLines.line(a.map { place(vc[i], $0) })
            }
        }
        vesLines.render(frameNode, 0x456e8d, .line, 0.72)

        var blocks = FleetBatch()
        for section in data.coils where section.count > 2 && section.allSatisfy(validPoint) {
            for angle in [a[0], a[84]] { blocks.face(section.map { place($0, angle) }) }
            if data.coils.count < 100 {
                let center = section.reduce(SIMD2<Double>.zero) { $0 + SIMD2($1[0], $1[1]) } / Double(section.count)
                arcs.line(a.map { place([center.x, center.y], $0) })
            }
        }
        arcs.render(frameNode, 0x4c4875)
        blocks.render(frameNode, 0xbd99f4, .triangles)
    }

    private func showChannels(_ data: FleetScene) {
        let phi = angles
        var paths = FleetBatch()
        let dense = data.probes.count > 160
        let r = (dense ? 0.0085 : 0.015) * sizeR
        let sphere = SCNSphere(radius: r); sphere.segmentCount = dense ? 6 : 9
        let box = SCNBox(width: r * 2.1, height: r * 2.1, length: r * 2.1, chamferRadius: 0)
        func mark(_ pts: Section, _ geometry: SCNGeometry, _ rgb: Int) {
            let mat = SCNMaterial(); mat.lightingModel = .constant; mat.diffuse.contents = fColor(rgb)
            geometry.materials = [mat]
            for p in pts where validPoint(p) {
                let node = SCNNode(geometry: geometry)
                node.position = place(p, cut); channelNode.addChildNode(node)
            }
        }
        let loopStep = max(1, data.loops.count / 64)
        for (idx, p) in data.loops.enumerated() where idx % loopStep == 0 && validPoint(p) {
            paths.line(phi.map { place(p, $0) })
        }
        paths.render(channelNode, 0xaf8c4d)
        mark(data.probes, sphere, 0xff9859)
        mark(data.loops, box, 0xffdd66)
    }

    private func showEdge(_ pts: Section) {
        guard pts.count > 2, pts.allSatisfy(validPoint) else { return }
        let phi = angles
        var body = FleetBatch(), front = FleetBatch(), lattice = FleetBatch()
        var prev = [Point3]()
        for i in stride(from: 0, through: 84, by: 2) {
            let slice = pts.map { place($0, phi[i]) }
            if i == 0 || i == 84 { front.line(slice, closed: true) }
            else if i % 12 == 0 { lattice.line(slice, closed: true) }
            if !prev.isEmpty {
                for j in pts.indices {
                    let next = (j + 1) % pts.count
                    body.face([prev[j], prev[next], slice[next], slice[j]])
                }
            }
            prev = slice
        }
        front.render(edgeNode, 0x51ffda)
        lattice.render(edgeNode, 0x228f89)
        body.render(edgeNode, 0x0fbba7, .triangles, 0.18)
    }
}
