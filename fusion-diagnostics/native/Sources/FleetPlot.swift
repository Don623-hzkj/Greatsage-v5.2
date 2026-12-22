import SwiftUI
import Charts

let fleetDark = Color(red: 0.047, green: 0.125, blue: 0.208)
let fleetOrange = Color(red: 1, green: 0.57, blue: 0.32)
let fleetYellow = Color(red: 1, green: 0.83, blue: 0.28)
let fleetMint = Color(red: 0.18, green: 0.84, blue: 0.74)
let fleetCyan = Color(red: 0.46, green: 0.76, blue: 0.92)
let fleetWarning = Color(red: 0.69, green: 0.28, blue: 0.03)

private struct D6Axes {
    let r, z, u: Double
    let a, b, c, e: Double
    let mid: CGPoint

    init(_ size: CGSize, _ d: D6Machine, sensors: [D6Point]) {
        var pts = d.wall + d.coils.flatMap { $0 } + d.passive.flatMap { $0 } + d.vesselPolys.flatMap { $0 }
        if !sensors.isEmpty {
            pts.append(contentsOf: sensors.map { [$0.r, $0.z] })
        }
        let rs = pts.map { $0[0] }.filter(\.isFinite)
        let zs = pts.map { $0[1] }.filter(\.isFinite)
        a = rs.min() ?? 0; b = rs.max() ?? 1
        c = zs.min() ?? -1; e = zs.max() ?? 1
        mid = CGPoint(x: size.width / 2, y: size.height / 2)
        u = max(1, min((size.width - 58) / max(0.05, b - a), (size.height - 38) / max(0.05, e - c)))
        r = (a + b) * 0.5; z = (c + e) * 0.5
    }

    func map(_ x: Double, _ y: Double) -> CGPoint {
        CGPoint(x: mid.x + (x - r) * u, y: mid.y - (y - z) * u)
    }
    func map(_ p: D6Point) -> CGPoint { map(p.r, p.z) }
    func path(_ pts: [[Double]]) -> Path {
        var p = Path()
        guard !pts.isEmpty else { return p }
        p.addLines(pts.map { map($0[0], $0[1]) })
        p.closeSubpath()
        return p
    }
}

private func niceGridStep(_ span: Double) -> Double {
    let target = max(span, 0.05) / 5.5
    let steps = [0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0]
    return steps.first { $0 >= target } ?? 5.0
}

private func formatTick(_ v: Double, step: Double) -> String {
    if abs(v) < 1e-9 { return "0" }
    if step >= 1.0 { return String(format: "%.0f", v) }
    if step >= 0.1 && abs(v * 10 - (v * 10).rounded()) < 1e-6 { return String(format: "%.1f", v) }
    return String(format: "%.2f", v)
}

struct FleetPlot: View {
    let machine: D6Machine
    let sensors: [D6Point]
    let contours: [[[Double]]]
    let axisPoint: [Double]?
    let conflicts: Set<Int>
    let selected: Int
    let showStructures: Bool
    let hudText: String?
    let onSelect: (Int) -> Void
    let move: (Int, Double, Double) -> Void
    @State private var dragging: Int?

    init(
        machine: D6Machine,
        sensors: [D6Point],
        contours: [[[Double]]],
        axisPoint: [Double]? = nil,
        conflicts: Set<Int>,
        selected: Int,
        showStructures: Bool = true,
        hudText: String? = nil,
        onSelect: @escaping (Int) -> Void,
        move: @escaping (Int, Double, Double) -> Void
    ) {
        self.machine = machine
        self.sensors = sensors
        self.contours = contours
        self.axisPoint = axisPoint
        self.conflicts = conflicts
        self.selected = selected
        self.showStructures = showStructures
        self.hudText = hudText
        self.onSelect = onSelect
        self.move = move
    }

    var body: some View {
        GeometryReader { g in
            let a = D6Axes(g.size, machine, sensors: sensors)
            ZStack(alignment: .bottomLeading) {
                Canvas { ctx, size in
                    let muted = Color.white.opacity(0.55)
                    func text(_ s: String, _ p: CGPoint) {
                        ctx.draw(Text(s).font(.system(size: 9.5, design: .monospaced)).foregroundColor(muted), at: p)
                    }
                    let visSpanR = Double(size.width) / a.u
                    let visSpanZ = Double(size.height) / a.u
                    let step = niceGridStep(max(visSpanR, visSpanZ))
                    let rStart = floor((a.r - visSpanR * 0.55) / step) * step
                    let rEnd = ceil((a.r + visSpanR * 0.55) / step) * step
                    let zStart = floor((a.z - visSpanZ * 0.55) / step) * step
                    let zEnd = ceil((a.z + visSpanZ * 0.55) / step) * step

                    var rv = rStart
                    while rv <= rEnd + 1e-9 {
                        if rv >= -1e-9 {
                            let x = a.map(rv, 0).x
                            if x > 28 && x < size.width - 30 {
                                var l = Path()
                                l.move(to: CGPoint(x: x, y: 0))
                                l.addLine(to: CGPoint(x: x, y: size.height - 18))
                                ctx.stroke(l, with: .color(.white.opacity(abs(rv) < 1e-9 ? 0.28 : 0.095)), lineWidth: abs(rv) < 1e-9 ? 0.9 : 0.55)
                                text(formatTick(rv, step: step), CGPoint(x: x, y: size.height - 9))
                            }
                        }
                        rv += step
                    }
                    var zv = zStart
                    while zv <= zEnd + 1e-9 {
                        let y = a.map(0, zv).y
                        if y > 22 && y < size.height - 22 {
                            var l = Path()
                            l.move(to: CGPoint(x: 28, y: y))
                            l.addLine(to: CGPoint(x: size.width, y: y))
                            ctx.stroke(l, with: .color(.white.opacity(abs(zv) < 1e-9 ? 0.24 : 0.095)), lineWidth: 0.55)
                            text(formatTick(zv, step: step), CGPoint(x: 15, y: y))
                        }
                        zv += step
                    }
                    text("Z/m", CGPoint(x: 15, y: 10))
                    text("R/m", CGPoint(x: size.width - 15, y: size.height - 9))

                    if showStructures {
                        let densePassives = machine.passive.count > 220
                        for p in machine.passive {
                            let path = a.path(p)
                            if densePassives {
                                ctx.stroke(path, with: .color(.white.opacity(0.24)), lineWidth: 0.5)
                            } else {
                                ctx.fill(path, with: .color(.white.opacity(0.22)))
                                ctx.stroke(path, with: .color(.white.opacity(0.30)), lineWidth: 0.35)
                            }
                        }
                        let denseCoils = machine.coils.count > 250
                        for p in machine.coils {
                            let line = a.path(p)
                            ctx.fill(line, with: .color(Color(red: 0.58, green: 0.54, blue: 0.98).opacity(denseCoils ? 0.52 : 0.62)))
                            if !denseCoils {
                                ctx.stroke(line, with: .color(.white.opacity(0.42)), lineWidth: 0.45)
                            }
                        }
                        for v in machine.vesselPolys {
                            ctx.stroke(a.path(v), with: .color(fleetCyan.opacity(0.68)), style: StrokeStyle(lineWidth: 1.0, dash: [4, 2.5]))
                        }
                    }

                    // Primary first wall / limiter
                    ctx.stroke(a.path(machine.wall), with: .color(.white.opacity(0.88)), lineWidth: 1.35)

                    // Converged MHD flux surfaces
                    for p in contours {
                        ctx.fill(a.path(p), with: .color(fleetMint.opacity(0.10)))
                        ctx.stroke(a.path(p), with: .color(fleetMint.opacity(0.62)), lineWidth: 0.9)
                    }
                    if let ax = axisPoint, ax.count >= 2 {
                        let c = a.map(ax[0], ax[1])
                        var cross = Path()
                        cross.move(to: CGPoint(x: c.x - 4.5, y: c.y)); cross.addLine(to: CGPoint(x: c.x + 4.5, y: c.y))
                        cross.move(to: CGPoint(x: c.x, y: c.y - 4.5)); cross.addLine(to: CGPoint(x: c.x, y: c.y + 4.5))
                        ctx.stroke(cross, with: .color(fleetMint), lineWidth: 1.3)
                    }

                    // Magnetic probes and flux loops
                    let dense = sensors.count > 220
                    let pRad: CGFloat = dense ? 1.8 : 2.5
                    let lRad: CGFloat = dense ? 2.4 : 3.4
                    for j in sensors.indices {
                        let p = sensors[j], q = a.map(p), c = p.isProbe ? fleetOrange : fleetYellow
                        let radius: CGFloat = p.isProbe ? pRad : lRad
                        let b = CGRect(x: q.x - radius, y: q.y - radius, width: 2 * radius, height: 2 * radius)
                        if let angle = p.angle, (!dense || selected == j) {
                            let len: CGFloat = selected == j ? 22 : 6.5
                            var arrow = Path()
                            arrow.move(to: q)
                            arrow.addLine(to: CGPoint(x: q.x + len * cos(angle), y: q.y - len * sin(angle)))
                            ctx.stroke(arrow, with: .color(selected == j ? .white : c), lineWidth: selected == j ? 1.7 : 0.75)
                        }
                        let dot = p.isProbe ? Path(ellipseIn: b) : Path(b)
                        ctx.fill(dot, with: .color(c))
                        ctx.stroke(dot, with: .color(fleetDark), lineWidth: dense ? 0.35 : 0.65)
                        if conflicts.contains(j) {
                            ctx.stroke(Path(ellipseIn: b.insetBy(dx: dense ? -1.8 : -3, dy: dense ? -1.8 : -3)),
                                       with: .color(Color(red: 1, green: 0.26, blue: 0.33)), lineWidth: dense ? 1.0 : 1.4)
                        }
                    }
                    if sensors.indices.contains(selected) {
                        let q = a.map(sensors[selected])
                        ctx.stroke(Path(ellipseIn: CGRect(x: q.x - 8, y: q.y - 8, width: 16, height: 16)), with: .color(.white), lineWidth: 2.2)
                    }
                }
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0).onChanged { v in
                    if dragging == nil {
                        let point = v.startLocation
                        var nearest = 17.0
                        for j in sensors.indices {
                            let q = a.map(sensors[j]), dist = hypot(point.x - q.x, point.y - q.y)
                            if dist < nearest { nearest = dist; dragging = j }
                        }
                        if let j = dragging { onSelect(j) }
                    }
                    guard let j = dragging, hypot(v.translation.width, v.translation.height) > 2 else { return }
                    move(j, a.r + (v.location.x - a.mid.x) / a.u, a.z - (v.location.y - a.mid.y) / a.u)
                }.onEnded { _ in dragging = nil })

                if let hudText, !hudText.isEmpty {
                    Text(hudText)
                        .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.92))
                        .padding(.horizontal, 8).padding(.vertical, 4)
                        .background(Color.black.opacity(0.52), in: RoundedRectangle(cornerRadius: 5))
                        .padding(.leading, 32).padding(.bottom, 22)
                        .allowsHitTesting(false)
                }
            }
        }.background(fleetDark, in: RoundedRectangle(cornerRadius: 7)).clipShape(RoundedRectangle(cornerRadius: 7))
    }
}

struct FleetTrace: View {
    let lang: AppLanguage
    let name, unit: String
    let readings: [Double]
    let baseline: [Double]?
    @Binding var frame: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(name).font(.system(size: 15, weight: .bold))
                Text("·  " + String(format: "%.5g", readings[frame]) + " " + unit).foregroundStyle(gsAccent).bold()
                Spacer()
                Text("Δpp  " + String(format: "%.4g", (readings.max() ?? 0) - (readings.min() ?? 0)) + " " + unit)
                    .font(.caption).foregroundStyle(gsMuted)
            }
            Chart {
                ForEach(readings.indices, id: \.self) { i in
                    LineMark(x: .value("ms", 4 * i), y: .value(unit, readings[i]), series: .value("data", "current"))
                        .foregroundStyle(gsAccent).lineStyle(StrokeStyle(lineWidth: 1.7))
                }
                if let baseline {
                    ForEach(baseline.indices, id: \.self) { i in
                        LineMark(x: .value("ms", 4 * i), y: .value(unit, baseline[i]), series: .value("data", "initial"))
                            .foregroundStyle(gsViolet).lineStyle(StrokeStyle(lineWidth: 1.25, dash: [5, 4]))
                    }
                }
                RuleMark(x: .value("ms", frame * 4)).foregroundStyle(.orange)
                PointMark(x: .value("ms", frame * 4), y: .value(unit, readings[frame])).foregroundStyle(.orange)
            }.chartYScale(domain: .automatic(includesZero: false)).chartYAxis { AxisMarks(position: .leading) }
                .chartXScale(domain: 0...200)
                .chartXSelection(value: Binding<Int?>(get: { nil }, set: { if let x = $0 { frame = max(0, min(50, Int((Double(x) / 4).rounded()))) } }))
                .frame(height: 145)
            HStack {
                Slider(value: Binding(get: { Double(frame) }, set: { frame = Int($0.rounded()) }), in: 0...50, step: 1)
                    .controlSize(.small)
                Text("\(frame * 4) ms").font(.callout.bold()).frame(width: 58, alignment: .trailing)
            }
            if baseline != nil {
                Text(lang.t("Purple · original position on the same grid", "紫色虚线为同一网格上的原测点", "紫の破線は同じ格子上の元位置", "보라색 점선은 같은 격자의 원래 위치"))
                    .font(.caption).foregroundStyle(gsViolet)
            }
        }.monospacedDigit()
    }
}
