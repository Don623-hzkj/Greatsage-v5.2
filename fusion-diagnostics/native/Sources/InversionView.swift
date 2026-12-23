import SwiftUI
import Charts
import UniformTypeIdentifiers

private typealias InvDict = [String: Any]
private let invAmber = Color(red: 0.72, green: 0.30, blue: 0.06)
private let invRed = Color(red: 0.78, green: 0.16, blue: 0.22)
private let invNavy = Color(red: 0.055, green: 0.135, blue: 0.225)

private func invNum(_ v: Any?) -> Double { (v as? NSNumber)?.doubleValue ?? .nan }
private func invFmt(_ v: Double?, _ d: Int = 3) -> String {
    guard let v, v.isFinite else { return "—" }
    if abs(v) >= 1e5 || (abs(v) < 1e-3 && v != 0) { return String(format: "%.3g", v) }
    return String(format: "%.*f", d, v)
}

private func exportJSON(_ data: InvDict, name: String, lang: AppLanguage) {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = name
    panel.allowedContentTypes = [.json]
    guard panel.runModal() == .OK, let url = panel.url else { return }
    do {
        let bytes = try JSONSerialization.data(withJSONObject: data, options: [.prettyPrinted, .sortedKeys])
        try bytes.write(to: url, options: .atomic)
    } catch {
        let alert = NSAlert()
        alert.messageText = lang.t("Export failed", "导出失败", "書き出し失敗", "내보내기 실패")
        alert.informativeText = url.lastPathComponent
        alert.runModal()
    }
}

private struct InvKPI: View {
    let label: String
    let value: String
    var sub: String? = nil
    var tint: Color = gsAccent
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).font(.system(size: 10.5, weight: .medium)).foregroundStyle(gsMuted).lineLimit(1)
            Text(value).font(.system(size: 16.5, weight: .bold, design: .rounded)).foregroundStyle(tint).lineLimit(1).minimumScaleFactor(0.68)
            if let sub, !sub.isEmpty {
                Text(sub).font(.system(size: 10)).foregroundStyle(gsMuted).lineLimit(1).minimumScaleFactor(0.75)
            }
        }
        .padding(.horizontal, 11).padding(.vertical, 9)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(gsRule, lineWidth: 0.8))
    }
}

// Diverging heatmap color for posterior correlation matrix [-1, 1]
private func corrColor(_ r: Double) -> Color {
    let x = max(-1, min(1, r))
    if x >= 0 {
        // White -> Greatsage Teal
        return Color(red: 1 - 0.92 * x, green: 1 - 0.45 * x, blue: 1 - 0.47 * x)
    } else {
        // White -> Crimson Coral
        let t = -x
        return Color(red: 1 - 0.14 * t, green: 1 - 0.72 * t, blue: 1 - 0.70 * t)
    }
}

// Diverging/sequential colormap for 2D fields
private func fieldColor(_ v: Double, lo: Double, hi: Double, mode: Int) -> Color {
    let t = max(0, min(1, (v - lo) / max(1e-12, hi - lo)))
    if mode == 1 {
        // Uncertainty: deep slate -> warm amber -> bright gold
        return Color(red: 0.08 + 0.90 * t, green: 0.14 + 0.66 * pow(t, 0.9), blue: 0.22 + 0.12 * (1 - t))
    } else if mode == 2 {
        // Current density Jphi: dark navy -> teal -> mint -> pale gold
        if t < 0.5 {
            let u = t * 2
            return Color(red: 0.05 + 0.05 * u, green: 0.13 + 0.48 * u, blue: 0.24 + 0.34 * u)
        } else {
            let u = (t - 0.5) * 2
            return Color(red: 0.10 + 0.88 * u, green: 0.61 + 0.33 * u, blue: 0.58 + 0.14 * u)
        }
    } else {
        // Magnetic flux psi: deep indigo -> blue -> teal -> bright cyan
        if t < 0.5 {
            let u = t * 2
            return Color(red: 0.05 + 0.04 * u, green: 0.11 + 0.35 * u, blue: 0.27 + 0.42 * u)
        } else {
            let u = (t - 0.5) * 2
            return Color(red: 0.09 + 0.42 * u, green: 0.46 + 0.48 * u, blue: 0.69 + 0.20 * u)
        }
    }
}

private struct InvProfileChart: View {
    let title: String
    let unit: String
    let rows: [InvDict]
    let tint: Color
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(title).font(.system(size: 12.5, weight: .bold))
                Spacer()
                Text(unit).font(.system(size: 10.5)).foregroundStyle(gsMuted)
            }
            Chart(rows.indices, id: \.self) { i in
                let r = rows[i]
                let x = invNum(r["psi"])
                AreaMark(x: .value("ψₙ", x), yStart: .value("lo", invNum(r["lo"])), yEnd: .value("hi", invNum(r["hi"])))
                    .foregroundStyle(tint.opacity(0.20))
                LineMark(x: .value("ψₙ", x), y: .value("truth", invNum(r["truth"])), series: .value("s", "truth"))
                    .foregroundStyle(invAmber).lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                LineMark(x: .value("ψₙ", x), y: .value("mean", invNum(r["mean"])), series: .value("s", "mean"))
                    .foregroundStyle(tint).lineStyle(StrokeStyle(lineWidth: 2.0))
            }
            .chartXScale(domain: 0...1)
            .chartXAxisLabel("ψₙ", position: .bottom, alignment: .trailing)
            .frame(height: 128)
        }
        .padding(10)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(gsRule, lineWidth: 0.8))
    }
}

private struct InvGPFieldMap: View {
    let title: String
    let machine: D6Machine
    let gridR: [Double]
    let gridZ: [Double]
    let values: [Double]
    let mode: Int // 0=psi, 1=sigma
    let axis: (r: Double, z: Double)?
    let sensors: [D6Point]
    let showSensors: Bool
    let unit: String

    var body: some View {
        let finite = values.filter(\.isFinite)
        let lo = mode == 1 ? 0.0 : (finite.min() ?? 0)
        let hi = max(lo + 1e-9, finite.max() ?? 1)
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title).font(.system(size: 12.5, weight: .bold))
                Spacer()
                Text(unit).font(.caption).foregroundStyle(gsMuted)
            }
            Canvas { ctx, size in
                guard gridR.count > 1, gridZ.count > 1 else { return }
                let allR = machine.wall.map { $0[0] } + gridR
                let allZ = machine.wall.map { $0[1] } + gridZ
                let r0 = allR.min() ?? 0, r1 = allR.max() ?? 1
                let z0 = allZ.min() ?? -1, z1 = allZ.max() ?? 1
                let u = min((size.width - 20) / max(0.05, r1 - r0), (size.height - 20) / max(0.05, z1 - z0))
                let cx = size.width * 0.5, cy = size.height * 0.5
                let mr = (r0 + r1) * 0.5, mz = (z0 + z1) * 0.5
                func xy(_ r: Double, _ z: Double) -> CGPoint { CGPoint(x: cx + (r - mr) * u, y: cy - (z - mz) * u) }

                let dr = gridR[1] - gridR[0], dz = gridZ[1] - gridZ[0]
                let cw = dr * u + 0.8, ch = dz * u + 0.8
                let nr = gridR.count
                for j in gridZ.indices {
                    for i in gridR.indices {
                        let v = values[j * nr + i]
                        guard v.isFinite else { continue }
                        let p = xy(gridR[i], gridZ[j])
                        ctx.fill(Path(CGRect(x: p.x - cw * 0.5, y: p.y - ch * 0.5, width: cw, height: ch)),
                                 with: .color(fieldColor(v, lo: lo, hi: hi, mode: mode)))
                    }
                }
                // Device wall
                var wp = Path()
                wp.addLines(machine.wall.map { xy($0[0], $0[1]) }); wp.closeSubpath()
                ctx.stroke(wp, with: .color(.white.opacity(0.92)), lineWidth: 1.4)

                // Axis crosshair
                if let ax = axis {
                    let p = xy(ax.r, ax.z)
                    var cross = Path()
                    cross.move(to: CGPoint(x: p.x - 6, y: p.y)); cross.addLine(to: CGPoint(x: p.x + 6, y: p.y))
                    cross.move(to: CGPoint(x: p.x, y: p.y - 6)); cross.addLine(to: CGPoint(x: p.x, y: p.y + 6))
                    ctx.stroke(cross, with: .color(.white), lineWidth: 1.8)
                }

                if showSensors {
                    let step = max(1, sensors.count / 90)
                    for (k, s) in sensors.enumerated() where k % step == 0 {
                        let p = xy(s.r, s.z)
                        let rad: CGFloat = s.isProbe ? 2.2 : 3.0
                        let rect = CGRect(x: p.x - rad, y: p.y - rad, width: rad * 2, height: rad * 2)
                        let path = s.isProbe ? Path(ellipseIn: rect) : Path(rect)
                        ctx.fill(path, with: .color(s.isProbe ? fleetOrange : fleetYellow))
                        ctx.stroke(path, with: .color(invNavy), lineWidth: 0.5)
                    }
                }
            }
            .frame(height: 290)
            .background(invNavy, in: RoundedRectangle(cornerRadius: 7))
            .clipShape(RoundedRectangle(cornerRadius: 7))

            HStack(spacing: 6) {
                Text(invFmt(lo, 3)).font(.system(size: 10, design: .monospaced))
                LinearGradient(colors: (0...16).map { fieldColor(lo + (hi - lo) * Double($0) / 16, lo: lo, hi: hi, mode: mode) },
                               startPoint: .leading, endPoint: .trailing)
                    .frame(height: 7).clipShape(Capsule())
                Text(invFmt(hi, 3)).font(.system(size: 10, design: .monospaced))
            }
        }.gsCard(11)
    }
}

private struct InvTomoMap: View {
    let title: String
    let machine: D6Machine
    let cells: [InvDict]
    let key: String
    let lo: Double
    let hi: Double
    let mode: Int // 2=Jphi, 1=sigma
    let centroid: (r: Double, z: Double)?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 12.5, weight: .bold))
            Canvas { ctx, size in
                let rs = machine.wall.map { $0[0] }, zs = machine.wall.map { $0[1] }
                let r0 = rs.min() ?? 0, r1 = rs.max() ?? 1, z0 = zs.min() ?? -1, z1 = zs.max() ?? 1
                let u = min((size.width - 20) / max(0.05, r1 - r0), (size.height - 20) / max(0.05, z1 - z0))
                let cx = size.width * 0.5, cy = size.height * 0.5
                let mr = (r0 + r1) * 0.5, mz = (z0 + z1) * 0.5
                func xy(_ r: Double, _ z: Double) -> CGPoint { CGPoint(x: cx + (r - mr) * u, y: cy - (z - mz) * u) }

                let patch = max(4.0, min(14.0, 0.085 * (r1 - r0) * u))
                for c in cells {
                    let v = invNum(c[key])
                    let p = xy(invNum(c["r"]), invNum(c["z"]))
                    ctx.fill(Path(CGRect(x: p.x - patch * 0.5, y: p.y - patch * 0.5, width: patch, height: patch)),
                             with: .color(fieldColor(v, lo: lo, hi: hi, mode: mode)))
                }
                for poly in machine.coils.prefix(40) {
                    var p = Path(); p.addLines(poly.map { xy($0[0], $0[1]) }); p.closeSubpath()
                    ctx.fill(p, with: .color(Color.purple.opacity(0.35)))
                }
                var wp = Path(); wp.addLines(machine.wall.map { xy($0[0], $0[1]) }); wp.closeSubpath()
                ctx.stroke(wp, with: .color(.white.opacity(0.9)), lineWidth: 1.35)
                if let c = centroid {
                    let p = xy(c.r, c.z)
                    var cr = Path()
                    cr.move(to: CGPoint(x: p.x - 5, y: p.y)); cr.addLine(to: CGPoint(x: p.x + 5, y: p.y))
                    cr.move(to: CGPoint(x: p.x, y: p.y - 5)); cr.addLine(to: CGPoint(x: p.x, y: p.y + 5))
                    ctx.stroke(cr, with: .color(.white), lineWidth: 1.6)
                }
            }
            .frame(height: 255)
            .background(invNavy, in: RoundedRectangle(cornerRadius: 7))
            .clipShape(RoundedRectangle(cornerRadius: 7))

            HStack(spacing: 6) {
                Text(invFmt(lo, 2)).font(.system(size: 10, design: .monospaced))
                LinearGradient(colors: (0...16).map { fieldColor(lo + (hi - lo) * Double($0) / 16, lo: lo, hi: hi, mode: mode) },
                               startPoint: .leading, endPoint: .trailing)
                    .frame(height: 7).clipShape(Capsule())
                Text(invFmt(hi, 2)).font(.system(size: 10, design: .monospaced))
            }
        }.gsCard(11)
    }
}

struct InversionView: View {
    @ObservedObject var studio: Studio
    @State private var tab = 0
    @State private var openDevice = "ITER"
    @State private var t1Device = "T1P_037"

    // Shared 6-diagnostic inversion controls
    @State private var diagEnabled: [String: Bool] = ["ts": true, "ece": true, "cxrs": true, "bolo": true, "sxr": true, "neutron": true]
    @State private var calibrate = true
    @State private var noiseScale = 1.0
    @State private var seed: UInt32 = 42
    @State private var jointResult: InvDict = [:]
    @State private var jointBusy = false

    // Magnetic GP controls
    @State private var gpMode = 0 // 0=EP00->EP01, 1=BP->FL, 2=FL->BP, 3=Joint 25% holdout
    @State private var gpFrame = 25
    @State private var gpResult: InvDict = [:]
    @State private var gpBusy = false

    // Current Tomography controls
    @State private var tomoMode = 0 // 0=Joint, 1=Probes, 2=Loops
    @State private var tomoPriorScale = 1.0
    @State private var tomoCorrRatio = 0.42
    @State private var tomoNoisePct = 1.5
    @State private var tomoResult: InvDict = [:]
    @State private var tomoBusy = false

    // Optimal Placement controls
    @State private var optMode = 0 // 0=Augment EP00, 1=From empty wall
    @State private var optCount = 8
    @State private var optResult: InvDict = [:]
    @State private var optBusy = false

    @State private var errorMsg: String?
    @State private var debugInit = false

    private var lang: AppLanguage { studio.lang }
    private var t: (String, String, String, String) -> String { lang.t }
    private var isOpen: Bool { studio.fleetCollection == .open21 }
    private var catalog: D6Catalog { isOpen ? studio.openFleet : studio.fleet }
    private var deviceId: String {
        get { isOpen ? openDevice : t1Device }
        nonmutating set { if isOpen { openDevice = newValue } else { t1Device = newValue } }
    }
    private var machine: D6Machine { catalog.find(deviceId) ?? catalog.devices[0] }
    private var catName: String { isOpen ? "open21" : "t1" }

    private var runKey: String {
        let diagSig = swIDs.map { (diagEnabled[$0] ?? false) ? "1" : "0" }.joined()
        return "\(tab)|\(catName)|\(machine.id)|\(diagSig)|\(calibrate)|\(noiseScale)|\(seed)|\(gpMode)|\(gpFrame)|\(tomoMode)|\(tomoPriorScale)|\(tomoCorrRatio)|\(tomoNoisePct)|\(optMode)|\(optCount)"
    }

    // MARK: - Solvers
    @MainActor private func runCurrentTab() async {
        errorMsg = nil
        switch tab {
        case 0: await runJoint()
        case 1: await runGP()
        case 2: await runTomo()
        default: await runOptimal()
        }
    }

    @MainActor private func runJoint() async {
        guard diagEnabled.values.contains(true) else {
            errorMsg = t("Enable at least one diagnostic.", "请至少启用一类诊断。", "少なくとも 1 つの診断を有効にしてください。", "최소 1개의 진단을 활성화하세요.")
            return
        }
        jointBusy = true
        let engine = studio.lab
        let args: InvDict = [
            "catalog": catName, "device": machine.id, "enabled": diagEnabled,
            "calibrate": calibrate, "noiseScale": noiseScale, "seed": Int(seed)
        ]
        do {
            let res = try await Task.detached(priority: .userInitiated) { try engine.call("invertAll", args) }.value
            if !Task.isCancelled { jointResult = res }
        } catch {
            if !Task.isCancelled { errorMsg = error.localizedDescription }
        }
        jointBusy = false
    }

    @MainActor private func runGP() async {
        gpBusy = true
        let engine = studio.lab
        let m = machine
        let f = max(0, min(50, gpFrame))
        let mode = gpMode
        let ep0 = m.episodes[0]
        let ep1 = m.episodes.count > 1 ? m.episodes[1] : ep0

        let wR = m.wall.map { $0[0] }, wZ = m.wall.map { $0[1] }
        let r0 = wR.min() ?? 0, r1 = wR.max() ?? 1, z0 = wZ.min() ?? -1, z1 = wZ.max() ?? 1
        let gridR = (0..<21).map { r0 + (r1 - r0) * Double($0) / 20.0 }
        let gridZ = (0..<29).map { z0 + (z1 - z0) * Double($0) / 28.0 }

        var sensors = [InvDict]()
        var usedMask = [Bool]()
        var evalTargets: [InvDict]? = nil

        for (i, s) in ep0.sensors.enumerated() {
            let label = s.isProbe ? "BP-\(i + 1)" : "FL-\(i + 1)"
            var row: InvDict = ["r": s.r, "z": s.z, "value": ep0.signals[i][f], "name": label]
            row["angle"] = s.angle as Any
            sensors.append(row)
            switch mode {
            case 1: usedMask.append(s.isProbe)
            case 2: usedMask.append(!s.isProbe)
            case 3: usedMask.append(i % 4 != 0)
            default: usedMask.append(true)
            }
        }
        if mode == 0 {
            evalTargets = ep1.sensors.enumerated().map { i, s in
                var row: InvDict = ["r": s.r, "z": s.z, "value": ep1.signals[i][f], "name": s.isProbe ? "TBP-\(i + 1)" : "TFL-\(i + 1)"]
                row["angle"] = s.angle as Any
                return row
            }
        }
        // Guard if device has no flux loops (e.g. TCABR) or no probes
        if !usedMask.contains(true) {
            usedMask = sensors.indices.map { $0 % 4 != 0 }
        }

        var args: InvDict = [
            "device": m.id, "rSpan": max(0.2, r1 - r0),
            "sensors": sensors, "usedMask": usedMask,
            "gridR": gridR, "gridZ": gridZ, "includeConst": true
        ]
        if let evalTargets { args["evalTargets"] = evalTargets }

        do {
            let res = try await Task.detached(priority: .userInitiated) { try engine.call("invertMagGP", args) }.value
            if !Task.isCancelled { gpResult = res }
        } catch {
            if !Task.isCancelled { errorMsg = error.localizedDescription }
        }
        gpBusy = false
    }

    @MainActor private func runTomo() async {
        tomoBusy = true
        let engine = studio.lab
        let m = machine
        let ep0 = m.episodes[0]
        var sensors = [InvDict]()
        var usedMask = [Bool]()
        for (i, s) in ep0.sensors.enumerated() {
            var row: InvDict = ["r": s.r, "z": s.z, "name": s.isProbe ? "BP-\(i + 1)" : "FL-\(i + 1)"]
            row["angle"] = s.angle as Any
            sensors.append(row)
            switch tomoMode {
            case 1: usedMask.append(s.isProbe)
            case 2: usedMask.append(!s.isProbe)
            default: usedMask.append(true)
            }
        }
        if !usedMask.contains(true) { usedMask = Array(repeating: true, count: sensors.count) }
        let args: InvDict = [
            "catalog": catName, "device": m.id, "sensors": sensors, "usedMask": usedMask,
            "priorScale": tomoPriorScale, "corrRatio": tomoCorrRatio,
            "noiseRel": tomoNoisePct / 100.0, "seed": Int(seed)
        ]
        do {
            let res = try await Task.detached(priority: .userInitiated) { try engine.call("invertTomo", args) }.value
            if !Task.isCancelled { tomoResult = res }
        } catch {
            if !Task.isCancelled { errorMsg = error.localizedDescription }
        }
        tomoBusy = false
    }

    @MainActor private func runOptimal() async {
        optBusy = true
        let engine = studio.lab
        let m = machine
        let wR = m.wall.map { $0[0] }
        let rSpan = max(0.2, (wR.max() ?? 1) - (wR.min() ?? 0))
        let ring = D6Ring(probes: 36, loops: 12, inset: 3.0, jitter: 0.0, seed: 42, searchPercent: 12).make(m, episode: 0)
        let cands: [InvDict] = ring.sensors.map { s in
            var row: InvDict = ["r": s.r, "z": s.z]
            row["angle"] = s.angle as Any
            return row
        }
        let existing: [InvDict] = optMode == 0 ? m.episodes[0].sensors.map { s in
            var row: InvDict = ["r": s.r, "z": s.z]
            row["angle"] = s.angle as Any
            return row
        } : []
        let args: InvDict = [
            "device": m.id, "wall": m.wall, "existing": existing,
            "candidates": cands, "kAdd": optCount, "rSpan": rSpan
        ]
        do {
            let res = try await Task.detached(priority: .userInitiated) { try engine.call("invertOptimal", args) }.value
            if !Task.isCancelled { optResult = res }
        } catch {
            if !Task.isCancelled { errorMsg = error.localizedDescription }
        }
        optBusy = false
    }

    // MARK: - Toolbar
    private var toolbar: some View {
        HStack(spacing: 10) {
            Picker("", selection: $studio.fleetCollection) {
                Text(t("Open-21", "合成 21", "模擬 21", "모의 21")).tag(FleetCollection.open21)
                Text(t("T1 10", "T1 虚拟 10", "T1 10", "T1 10")).tag(FleetCollection.t1)
            }.labelsHidden().pickerStyle(.segmented).fixedSize()

            Picker("", selection: Binding(get: { machine.id }, set: { deviceId = $0 })) {
                ForEach(catalog.devices) { d in
                    Text(d.isOpen ? "\(d.id) · \(Int(d.ip))kA · \(String(format: "%.1f", d.bt ?? 0))T" : "\(d.id) · \(Int(d.ip))kA").tag(d.id)
                }
            }.labelsHidden().frame(width: 215)

            Divider().frame(height: 20)

            Picker("", selection: $tab) {
                Text(t("6-Diag Joint", "六诊断联合反演", "6種統合逆解析", "6종 통합 역해석")).tag(0)
                Text(t("Magnetic GP", "磁通/磁场重建", "磁場GP再構成", "자기장 GP 재구성")).tag(1)
                Text(t("Jφ Tomo", "电流层析", "電流トモグラフィ", "전류 단층")).tag(2)
                Text(t("Optimal Design", "智能布点优化", "最適配置設計", "최적 배치 설계")).tag(3)
            }.labelsHidden().pickerStyle(.segmented).fixedSize()

            Spacer()

            Button {
                let payload = tab == 0 ? jointResult : tab == 1 ? gpResult : tab == 2 ? tomoResult : optResult
                let tag = ["joint6", "magGP", "tomoJphi", "optimalDesign"][tab]
                exportJSON(payload, name: "Greatsage-\(machine.id)-\(tag).json", lang: lang)
            } label: {
                Label("JSON", systemImage: "square.and.arrow.up")
            }.disabled((tab == 0 ? jointResult : tab == 1 ? gpResult : tab == 2 ? tomoResult : optResult).isEmpty)
        }.padding(.horizontal, 16).padding(.vertical, 10).background(Color.white)
    }

    // MARK: - Tab 0: 6-Diagnostic Joint Bayesian Inversion
    private var jointView: some View {
        let params = jointResult["parameters"] as? [InvDict] ?? []
        let corr = jointResult["corr"] as? [[Double]] ?? []
        let diags = jointResult["diagnostics"] as? [InvDict] ?? []
        let profs = jointResult["profiles"] as? [String: [InvDict]] ?? [:]
        let bits = invNum(jointResult["infoGainBits"])
        let maxZ = params.map { abs(invNum($0["zError"])) }.max() ?? 0
        return VStack(alignment: .leading, spacing: 12) {
            // Control strip
            HStack(spacing: 10) {
                Text(t("Diagnostics", "联合诊断源", "統合診断", "통합 진단")).font(.system(size: 11.5, weight: .bold)).foregroundStyle(gsMuted)
                ForEach(swIDs, id: \.self) { id in
                    let on = diagEnabled[id] ?? false
                    Button { diagEnabled[id] = !on } label: {
                        Text(lang.word(id).prefix(6))
                            .font(.system(size: 11, weight: .semibold))
                            .padding(.horizontal, 8).padding(.vertical, 4)
                            .foregroundStyle(on ? Color.white : gsInk)
                            .background(on ? gsAccent : gsPaper, in: RoundedRectangle(cornerRadius: 5))
                            .overlay(RoundedRectangle(cornerRadius: 5).stroke(on ? gsAccent : gsRule))
                    }.buttonStyle(.plain)
                }
                Spacer()
                Toggle(t("Nuisance calib.", "联合标定增益", "校正推定", "보정 추정"), isOn: $calibrate).controlSize(.small)
                HStack(spacing: 4) {
                    Text(t("Noise", "噪声", "雑音", "잡음") + " ×\(String(format: "%.1f", noiseScale))").font(.caption).foregroundStyle(gsMuted)
                    Slider(value: $noiseScale, in: 0.4...3.0, step: 0.2).frame(width: 82).controlSize(.small)
                }
                Button { seed = seed &+ 137 } label: { Image(systemName: "shuffle") }.help(t("Resample noise", "重采样噪声", "雑音再生成", "잡음 재생성"))
            }.gsCard(11)

            if jointBusy && jointResult.isEmpty {
                ProgressView(t("Running MINERVA joint inversion…", "正在执行全诊断联合反演…", "統合逆解析を実行中…", "통합 역해석 실행 중…"))
                    .frame(maxWidth: .infinity, minHeight: 240)
            } else if !params.isEmpty {
                HStack(spacing: 10) {
                    InvKPI(label: t("Info Gain (KL)", "信息增益 (KL)", "情報利得", "정보 이득"), value: "\(invFmt(bits, 1)) bits", sub: t("Prior → Posterior", "先验 → 后验", "事前→事後", "사전→사후"), tint: gsAccent)
                    InvKPI(label: t("Channels", "观测通道数", "観測数", "관측 수"), value: "\(Int(invNum(jointResult["nObs"])))", sub: "\(diags.filter { ($0["used"] as? Bool) == true }.count) / 6 " + t("active", "启用", "有効", "활성"), tint: gsInk)
                    InvKPI(label: t("MAP Iters", "LM 迭代步数", "反復数", "반복 수"), value: "\(Int(invNum(jointResult["iters"])))", sub: "\(Int(invNum(jointResult["nParams"]))) " + t("parameters", "个参数", "変数", "매개변수"), tint: gsViolet)
                    InvKPI(label: t("Max |z| Error", "最大 |z| 偏差", "最大 |z|", "최대 |z|"), value: invFmt(maxZ, 2), sub: maxZ <= 2.2 ? t("Well calibrated", "校准良好", "良好", "양호") : t("Check tension", "存在张力", "要確認", "점검 필요"), tint: maxZ <= 2.2 ? gsAccent : invAmber)
                    InvKPI(label: t("Device Equilibrium", "装置平衡", "装置平衡", "장치 평형"), value: machine.id, sub: "\(Int(machine.ip)) kA · \(invFmt(machine.bt, 2)) T", tint: familyColor(machine.route))
                }

                // 4 Reconstructed radial profiles with 95% credible bands
                HStack(spacing: 10) {
                    InvProfileChart(title: "nₑ(ψₙ)", unit: "10¹⁹ m⁻³", rows: profs["ne"] ?? [], tint: gsAccent)
                    InvProfileChart(title: "Tₑ(ψₙ)", unit: "keV", rows: profs["te"] ?? [], tint: Color(red: 0.14, green: 0.42, blue: 0.85))
                    InvProfileChart(title: "Tᵢ(ψₙ)", unit: "keV", rows: profs["ti"] ?? [], tint: gsViolet)
                    InvProfileChart(title: "v_φ(ψₙ)", unit: "km/s", rows: profs["v"] ?? [], tint: Color(red: 0.08, green: 0.56, blue: 0.48))
                }

                HStack(alignment: .top, spacing: 12) {
                    // Posterior Parameter Table
                    VStack(alignment: .leading, spacing: 7) {
                        HStack {
                            Text(t("Joint Posterior Parameters (95% CI)", "联合后验参数估计（95% 可信区间）", "事後パラメータ", "사후 매개변수")).font(.headline)
                            Spacer()
                            if jointBusy { ProgressView().controlSize(.mini) }
                        }
                        Grid(alignment: .trailing, horizontalSpacing: 11, verticalSpacing: 6) {
                            GridRow {
                                Text(t("Param", "参数", "変数", "변수")).gridColumnAlignment(.leading)
                                Text(t("Truth", "真值", "真値", "참값"))
                                Text(t("MAP ± 1σ", "后验 ± 1σ", "事後±1σ", "사후±1σ"))
                                Text(t("95% CI", "95% 区间", "95%区間", "95% 구간"))
                                Text(t("Shrink", "收缩率", "縮小率", "수축률"))
                                Text("z")
                            }.font(.caption.bold()).foregroundStyle(gsMuted)
                            Divider()
                            ForEach(params.indices, id: \.self) { i in
                                let p = params[i]
                                let z = invNum(p["zError"])
                                GridRow {
                                    Text((p["label"] as? String ?? "") + " " + (p["unit"] as? String ?? ""))
                                        .fontWeight(.semibold).gridColumnAlignment(.leading)
                                    Text(invFmt(invNum(p["truth"]), 3)).foregroundStyle(invAmber)
                                    Text("\(invFmt(invNum(p["mean"]), 3)) ± \(invFmt(invNum(p["sd"]), 3))").fontWeight(.medium)
                                    Text("[\(invFmt(invNum(p["lo"]), 2)), \(invFmt(invNum(p["hi"]), 2))]").foregroundStyle(gsMuted)
                                    Text("\(invFmt(invNum(p["shrinkPct"]), 1))%").foregroundStyle(gsAccent)
                                    Text(invFmt(z, 2)).foregroundStyle(abs(z) > 2.2 ? invRed : gsInk)
                                }.font(.system(size: 11.5))
                            }
                        }
                        Divider()
                        // Per-diagnostic chi2/dof bar
                        Text(t("Per-Diagnostic Goodness of Fit (χ²/dof, incl. held-out)", "各诊断拟合优度 χ²/dof（含留出未启用诊断）", "診断別適合度", "진단별 적합도")).font(.caption.bold()).foregroundStyle(gsMuted)
                        HStack(spacing: 6) {
                            ForEach(diags.indices, id: \.self) { i in
                                let d = diags[i]
                                let used = (d["used"] as? Bool) == true
                                let rchi = invNum(d["reducedChi2"])
                                VStack(spacing: 2) {
                                    Text((d["id"] as? String ?? "").uppercased()).font(.system(size: 10, weight: .bold))
                                    Text(invFmt(rchi, 2)).font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(used ? (rchi > 2.0 ? invAmber : gsAccent) : gsMuted)
                                    Text(used ? t("in fit", "拟合", "使用", "사용") : t("holdout", "留出", "除外", "제외")).font(.system(size: 9)).foregroundStyle(gsMuted)
                                }
                                .frame(maxWidth: .infinity).padding(.vertical, 5)
                                .background(used ? gsPaper : Color.clear, in: RoundedRectangle(cornerRadius: 5))
                                .overlay(RoundedRectangle(cornerRadius: 5).stroke(used ? gsAccent.opacity(0.35) : gsRule))
                            }
                        }
                    }.gsCard(13).frame(maxWidth: .infinity)

                    // Correlation Matrix Heatmap
                    VStack(alignment: .leading, spacing: 7) {
                        Text(t("Posterior Correlation Matrix", "后验相关系数矩阵", "事後相関行列", "사후 상관 행렬")).font(.headline)
                        let n = corr.count
                        if n > 0 {
                            VStack(spacing: 2) {
                                HStack(spacing: 2) {
                                    Text("").frame(width: 34)
                                    ForEach(0..<n, id: \.self) { j in
                                        Text(params[j]["label"] as? String ?? "").font(.system(size: 9, weight: .bold))
                                            .frame(maxWidth: .infinity)
                                    }
                                }
                                ForEach(0..<n, id: \.self) { i in
                                    HStack(spacing: 2) {
                                        Text(params[i]["label"] as? String ?? "").font(.system(size: 9, weight: .bold))
                                            .frame(width: 34, alignment: .leading)
                                        ForEach(0..<n, id: \.self) { j in
                                            let r = corr[i][j]
                                            Text(String(format: "%.1f", r))
                                                .font(.system(size: 8.5, weight: i == j ? .bold : .regular))
                                                .foregroundStyle(abs(r) > 0.55 ? .white : gsInk)
                                                .frame(maxWidth: .infinity).frame(height: 24)
                                                .background(corrColor(r), in: RoundedRectangle(cornerRadius: 3))
                                        }
                                    }
                                }
                            }
                        }
                        Text(t("Teal = +1, Coral = −1. Turn diagnostics off above to see degeneracies emerge (e.g. nₑ₀–Zₑff without SXR/TS).",
                               "青绿 = +1，珊瑚红 = −1。关闭上方任意诊断可实时观察参数简并度变化（例如关闭 SXR/TS 后 nₑ₀ 与 Zₑff 强负相关）。",
                               "緑=+1、赤=-1。上の診断をオフにして縮退の変化を確認できます。",
                               "청록=+1, 적색=-1. 위 진단을 꺼서 매개변수 축퇴를 확인하세요."))
                            .font(.system(size: 10.5)).foregroundStyle(gsMuted).fixedSize(horizontal: false, vertical: true)
                    }.gsCard(13).frame(width: 365)
                }
            }
        }
    }

    // MARK: - Tab 1: Magnetic GP Field & Flux Inversion
    private var gpView: some View {
        let metrics = gpResult["metrics"] as? InvDict ?? [:]
        let gridR = gpResult["gridR"] as? [Double] ?? []
        let gridZ = gpResult["gridZ"] as? [Double] ?? []
        let psiMap = gpResult["psiMap"] as? [Double] ?? []
        let sdMap = gpResult["sdMap"] as? [Double] ?? []
        let axDict = gpResult["axis"] as? InvDict
        let ax = axDict.map { (r: invNum($0["r"]), z: invNum($0["z"])) }
        let evalRows = gpResult["evalRows"] as? [InvDict] ?? []
        let trainPts = machine.episodes[0].sensors
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Picker("", selection: $gpMode) {
                    Text(t("Cross-layout (EP00→EP01)", "跨布局验证 (EP00→EP01)", "配置間検証", "배치 간 검증")).tag(0)
                    Text(t("Probes → Loops", "探针预测磁通环", "探針→磁束環", "탐침→루프")).tag(1)
                    Text(t("Loops → Probes", "磁通环预测探针", "磁束環→探針", "루프→탐침")).tag(2)
                    Text(t("Joint 25% holdout", "联合 25% 留出", "25% 除外検証", "25% 제외 검증")).tag(3)
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Spacer()
                Text(t("Frame", "时刻", "時刻", "프레임") + " \(gpFrame * 4) ms").font(.caption.bold()).frame(width: 90, alignment: .trailing)
                Slider(value: Binding(get: { Double(gpFrame) }, set: { gpFrame = Int($0.rounded()) }), in: 0...50, step: 1)
                    .frame(width: 170).controlSize(.small)
            }.gsCard(11)

            if gpBusy && gpResult.isEmpty {
                ProgressView(t("Solving GP magnetic field reconstruction…", "正在求解高斯过程磁通重建…", "GP 磁場再構成中…", "GP 자기장 재구성 중…"))
                    .frame(maxWidth: .infinity, minHeight: 240)
            } else if !gridR.isEmpty {
                HStack(spacing: 10) {
                    InvKPI(label: t("Reconstructed Axis", "重建磁轴 (R, Z)", "再構成磁軸", "재구성 자기축"), value: "(\(invFmt(ax?.r, 2)), \(invFmt(ax?.z, 2))) m", sub: "ψₐₓ \(invFmt(invNum(axDict?["psi"]), 3)) Wb/rad", tint: gsAccent)
                    InvKPI(label: t("BP Holdout MAE", "磁探针留出 MAE", "BP MAE", "BP MAE"), value: "\(invFmt(invNum(metrics["bpMAE_mT"]), 2)) mT", sub: "Rel L₂ \(invFmt(invNum(metrics["bpRelL2Pct"]), 1))% · Cov \(invFmt(invNum(metrics["bpCoverage95"]), 0))%", tint: invNum(metrics["bpRelL2Pct"]) > 35 ? invAmber : gsAccent)
                    InvKPI(label: t("FL Holdout MAE", "磁通环留出 MAE", "FL MAE", "FL MAE"), value: "\(invFmt(invNum(metrics["flMAE_mWb"]), 2)) mWb", sub: "Rel L₂ \(invFmt(invNum(metrics["flRelL2Pct"]), 1))% · Cov \(invFmt(invNum(metrics["flCoverage95"]), 0))%", tint: invNum(metrics["flRelL2Pct"]) > 35 ? invAmber : gsAccent)
                    InvKPI(label: t("95% CI Anomalies", "异常留出通道", "異常チャネル", "이상 채널"), value: "\(Int(invNum(metrics["anomalies"]))) / \(Int(invNum(gpResult["nHoldout"])))", sub: "ℓ = \(invFmt(invNum(gpResult["lengthScale_m"]), 2)) m · η = \(invFmt(invNum(gpResult["noiseRatio"]), 3))", tint: Int(invNum(metrics["anomalies"])) > 10 ? invRed : gsInk)
                }

                HStack(spacing: 12) {
                    InvGPFieldMap(title: t("Reconstructed Flux ψ(R, Z)", "重建极向磁通 ψ(R, Z)", "再構成磁束 ψ", "재구성 자속 ψ"),
                                  machine: machine, gridR: gridR, gridZ: gridZ, values: psiMap, mode: 0, axis: ax, sensors: trainPts, showSensors: true, unit: "Wb/rad")
                    InvGPFieldMap(title: t("Posterior Uncertainty σ_ψ(R, Z)", "后验不确定度 σ_ψ(R, Z)", "不確かさ σ_ψ", "불확실성 σ_ψ"),
                                  machine: machine, gridR: gridR, gridZ: gridZ, values: sdMap, mode: 1, axis: ax, sensors: trainPts, showSensors: false, unit: "Wb/rad")
                }

                if !evalRows.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(t("Holdout Channel Validation & Anomaly Detector", "留出通道预测校验与异常检测", "検証チャネル一覧", "제외 채널 검증")).font(.headline)
                            Spacer()
                            Text(t("Showing up to 40 sorted channels · Red = outside 95% CI", "红字 = 超出 95% 预测区间（类似 T1P_081 BP-77 异常）", "赤=95%区間外", "적색=95% 구간 초과")).font(.caption).foregroundStyle(gsMuted)
                        }
                        Grid(alignment: .trailing, horizontalSpacing: 14, verticalSpacing: 4) {
                            GridRow {
                                Text(t("Channel", "通道", "CH", "채널")).gridColumnAlignment(.leading)
                                Text("R / m"); Text("Z / m")
                                Text(t("Truth", "真值", "真値", "참값"))
                                Text(t("Pred ± σ", "预测 ± σ", "予測±σ", "예측±σ"))
                                Text("z")
                            }.font(.caption.bold()).foregroundStyle(gsMuted)
                            ForEach(0..<min(20, evalRows.count), id: \.self) { i in
                                let r = evalRows[i]
                                let cov = (r["covered"] as? Bool) ?? true
                                let sc = 1000.0
                                GridRow {
                                    Text(r["name"] as? String ?? "").fontWeight(.semibold).gridColumnAlignment(.leading)
                                    Text(invFmt(invNum(r["r"]), 3)); Text(invFmt(invNum(r["z"]), 3))
                                    Text(invFmt(invNum(r["truth"]) * sc, 3))
                                    Text("\(invFmt(invNum(r["pred"]) * sc, 3)) ± \(invFmt(invNum(r["sd"]) * sc, 3))")
                                    Text(invFmt(invNum(r["zScore"]), 2)).foregroundStyle(cov ? gsAccent : invRed).fontWeight(cov ? .regular : .bold)
                                }.font(.system(size: 11))
                            }
                        }
                    }.gsCard(12)
                }
            }
        }
    }

    // MARK: - Tab 2: Green-Function Current Density Tomography
    private var tomoView: some View {
        let cells = tomoResult["cells"] as? [InvDict] ?? []
        let jMax = invNum(tomoResult["jMax"])
        let sdMax = invNum(tomoResult["sdMax"])
        let cent = cells.isEmpty ? nil : (r: invNum(tomoResult["centroidR"]), z: invNum(tomoResult["centroidZ"]))
        let ipTrue = invNum(tomoResult["ipTrue_kA"])
        let ipMean = invNum(tomoResult["ipMean_kA"])
        let ipSd = invNum(tomoResult["ipSd_kA"])
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 14) {
                Picker("", selection: $tomoMode) {
                    Text(t("Joint (BP + FL)", "联合（探针+磁通环）", "統合", "통합")).tag(0)
                    Text(t("Probes only", "仅磁探针", "探針のみ", "탐침만")).tag(1)
                    Text(t("Loops only", "仅磁通环", "磁束環のみ", "루프만")).tag(2)
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                HStack(spacing: 4) {
                    Text(t("Prior σ", "先验 σ", "事前σ", "사전σ") + " ×\(invFmt(tomoPriorScale, 1))").font(.caption).foregroundStyle(gsMuted)
                    Slider(value: $tomoPriorScale, in: 0.3...2.5, step: 0.1).frame(width: 90).controlSize(.small)
                }
                HStack(spacing: 4) {
                    Text("ℓ/a \(invFmt(tomoCorrRatio, 2))").font(.caption).foregroundStyle(gsMuted)
                    Slider(value: $tomoCorrRatio, in: 0.2...0.85, step: 0.05).frame(width: 90).controlSize(.small)
                }
                HStack(spacing: 4) {
                    Text(t("Noise", "噪声", "雑音", "잡음") + " \(invFmt(tomoNoisePct, 1))%").font(.caption).foregroundStyle(gsMuted)
                    Slider(value: $tomoNoisePct, in: 0.5...5.0, step: 0.5).frame(width: 82).controlSize(.small)
                }
                Spacer()
            }.gsCard(11)

            if tomoBusy && tomoResult.isEmpty {
                ProgressView(t("Computing axisymmetric Green's function tomography…", "正在求解轴对称格林函数电流层析…", "グリーン関数電流トモグラフィ計算中…", "그린 함수 전류 단층 계산 중…"))
                    .frame(maxWidth: .infinity, minHeight: 240)
            } else if !cells.isEmpty {
                HStack(spacing: 10) {
                    InvKPI(label: t("Reconstructed Iₚ", "反演总电流 Iₚ ± 1σ", "再構成 Iₚ", "재구성 Iₚ"), value: "\(invFmt(ipMean, 1)) ± \(invFmt(ipSd, 1)) kA", sub: t("True", "真值", "真値", "참값") + " \(invFmt(ipTrue, 1)) kA", tint: gsAccent)
                    InvKPI(label: "Jφ NRMSE", value: "\(invFmt(invNum(tomoResult["nrmsePct"]), 1))%", sub: "\(Int(invNum(tomoResult["nCells"]))) " + t("plasma cells", "网格单元", "セル", "셀"), tint: gsViolet)
                    InvKPI(label: t("Current Centroid", "电流质心 (R_J, Z_J)", "電流重心", "전류 중심"), value: "(\(invFmt(cent?.r, 3)), \(invFmt(cent?.z, 3))) m", sub: "ℓ = \(invFmt(invNum(tomoResult["corrLength_m"]), 2)) m", tint: gsInk)
                    InvKPI(label: t("Active Channels", "参与反演通道", "使用チャネル", "사용 채널"), value: "\(Int(invNum(tomoResult["nSensors"])))", sub: t("Elliptic K/E Green's", "解析椭圆积分核", "楕円積分核", "타원적분 커널"), tint: gsAccent)
                }
                HStack(spacing: 12) {
                    InvTomoMap(title: t("Truth Jφ [MA/m²]", "真实电流密度 Jφ [MA/m²]", "真値 Jφ", "참값 Jφ"), machine: machine, cells: cells, key: "truth", lo: 0, hi: jMax, mode: 2, centroid: cent)
                    InvTomoMap(title: t("Posterior Mean Jφ [MA/m²]", "后验均值 Jφ [MA/m²]", "事後平均 Jφ", "사후 평균 Jφ"), machine: machine, cells: cells, key: "mean", lo: 0, hi: jMax, mode: 2, centroid: cent)
                    InvTomoMap(title: t("Uncertainty σ_J [MA/m²]", "不确定度 σ_J [MA/m²]", "不確かさ σ_J", "불확실성 σ_J"), machine: machine, cells: cells, key: "sd", lo: 0, hi: sdMax, mode: 1, centroid: nil)
                }
            }
        }
    }

    // MARK: - Tab 3: Bayesian D-Optimal Sensor Placement
    private var optimalView: some View {
        let recs = optResult["recommendations"] as? [InvDict] ?? []
        let existing = optMode == 0 ? machine.episodes[0].sensors : []
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 14) {
                Picker("", selection: $optMode) {
                    Text(t("Augment current layout", "在当前布局上补盲", "現行配置に増設", "현재 배치 보강")).tag(0)
                    Text(t("Design from empty wall", "空第一壁从零优化", "新規最適設計", "빈 벽에서 설계")).tag(1)
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Stepper(t("Add sensors", "新增传感器数", "追加数", "추가 수") + "  \(optCount)", value: $optCount, in: 4...16).fixedSize()
                Spacer()
                if !recs.isEmpty {
                    Text(t("Total Gain", "总信息增益", "総利得", "총 이득") + "  +\(invFmt(invNum(optResult["totalBits"]), 2)) bits")
                        .font(.system(size: 13, weight: .bold)).foregroundStyle(gsAccent)
                }
            }.gsCard(11)

            if optBusy && optResult.isEmpty {
                ProgressView(t("Computing D-optimal sensor sites…", "正在执行贝叶斯 D-最优布点搜索…", "最適配置を探索中…", "최적 배치 탐색 중…"))
                    .frame(maxWidth: .infinity, minHeight: 240)
            } else if !recs.isEmpty {
                HStack(alignment: .top, spacing: 12) {
                    // Wall + existing + numbered optimal sites
                    VStack(alignment: .leading, spacing: 6) {
                        Text(t("Recommended High-Information Sites", "推荐高信息增益布点位置", "推奨配置地点", "권장 고정보 위치")).font(.headline)
                        Canvas { ctx, size in
                            let rs = machine.wall.map { $0[0] }, zs = machine.wall.map { $0[1] }
                            let r0 = rs.min() ?? 0, r1 = rs.max() ?? 1, z0 = zs.min() ?? -1, z1 = zs.max() ?? 1
                            let u = min((size.width - 42) / max(0.05, r1 - r0), (size.height - 42) / max(0.05, z1 - z0))
                            let cx = size.width * 0.5, cy = size.height * 0.5
                            let mr = (r0 + r1) * 0.5, mz = (z0 + z1) * 0.5
                            func xy(_ r: Double, _ z: Double) -> CGPoint { CGPoint(x: cx + (r - mr) * u, y: cy - (z - mz) * u) }
                            var wp = Path(); wp.addLines(machine.wall.map { xy($0[0], $0[1]) }); wp.closeSubpath()
                            ctx.stroke(wp, with: .color(.white.opacity(0.85)), lineWidth: 1.5)
                            for s in existing.enumerated().compactMap({ i, x in i % max(1, existing.count / 90) == 0 ? x : nil }) {
                                let p = xy(s.r, s.z)
                                ctx.fill(Path(ellipseIn: CGRect(x: p.x - 2, y: p.y - 2, width: 4, height: 4)), with: .color(.white.opacity(0.35)))
                            }
                            for rec in recs {
                                let p = xy(invNum(rec["r"]), invNum(rec["z"]))
                                let rank = Int(invNum(rec["rank"]))
                                let badge = CGRect(x: p.x - 9, y: p.y - 9, width: 18, height: 18)
                                ctx.fill(Path(ellipseIn: badge), with: .color(fleetMint))
                                ctx.stroke(Path(ellipseIn: badge), with: .color(invNavy), lineWidth: 1.4)
                                ctx.draw(Text("\(rank)").font(.system(size: 9.5, weight: .bold)).foregroundColor(invNavy), at: p)
                            }
                        }
                        .frame(height: 360)
                        .background(invNavy, in: RoundedRectangle(cornerRadius: 7))
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                    }.gsCard(12).frame(maxWidth: .infinity)

                    VStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(t("Cumulative Information Gain", "累积互信息增益 (bits)", "累積情報利得", "누적 정보 이득")).font(.headline)
                            Chart(recs.indices, id: \.self) { i in
                                let r = recs[i]
                                LineMark(x: .value("#", Int(invNum(r["rank"]))), y: .value("bits", invNum(r["cumBits"])))
                                    .foregroundStyle(gsAccent).lineStyle(StrokeStyle(lineWidth: 2.2))
                                PointMark(x: .value("#", Int(invNum(r["rank"]))), y: .value("bits", invNum(r["cumBits"])))
                                    .foregroundStyle(fleetOrange)
                            }.frame(height: 150)
                        }.gsCard(12)

                        VStack(alignment: .leading, spacing: 6) {
                            Text(t("Ranked Recommendations", "推荐测点排序", "推奨ランキング", "권장 순위")).font(.headline)
                            Grid(alignment: .trailing, horizontalSpacing: 12, verticalSpacing: 5) {
                                GridRow {
                                    Text("#").gridColumnAlignment(.leading)
                                    Text(t("Type", "类型", "種別", "유형"))
                                    Text("R / m"); Text("Z / m")
                                    Text(t("+Bits", "单点增益", "増分", "증가"))
                                }.font(.caption.bold()).foregroundStyle(gsMuted)
                                ForEach(recs.indices, id: \.self) { i in
                                    let r = recs[i]
                                    let isP = (r["isProbe"] as? Bool) ?? false
                                    GridRow {
                                        Text("\(Int(invNum(r["rank"])))").bold().foregroundStyle(gsAccent).gridColumnAlignment(.leading)
                                        Text(isP ? "BP" : "FL").foregroundStyle(isP ? invAmber : gsViolet)
                                        Text(invFmt(invNum(r["r"]), 3)); Text(invFmt(invNum(r["z"]), 3))
                                        Text("+\(invFmt(invNum(r["gainBits"]), 2))").bold()
                                    }.font(.system(size: 11.5))
                                }
                            }
                        }.gsCard(12)
                    }.frame(width: 380)
                }
            }
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            toolbar
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let errorMsg {
                        Label(errorMsg, systemImage: "exclamationmark.triangle.fill")
                            .font(.callout).foregroundStyle(invRed).gsCard(10)
                    }
                    switch tab {
                    case 0: jointView
                    case 1: gpView
                    case 2: tomoView
                    default: optimalView
                    }
                }.padding(15)
            }
        }
        .foregroundStyle(gsInk).tint(gsAccent).monospacedDigit()
        .background(gsPaper)
        .task(id: runKey) {
            try? await Task.sleep(nanoseconds: 50_000_000)
            if !Task.isCancelled { await runCurrentTab() }
        }
        .onAppear {
            if let linkedDev = studio.invertDevice {
                if studio.openFleet.find(linkedDev) != nil {
                    studio.fleetCollection = .open21
                    openDevice = linkedDev
                } else if studio.fleet.find(linkedDev) != nil {
                    studio.fleetCollection = .t1
                    t1Device = linkedDev
                }
                studio.invertDevice = nil
            }
            #if GS_CAPTURE
            if studio.preview && !debugInit {
                debugInit = true
                let env = ProcessInfo.processInfo.environment
                if env["GS_COLLECTION"] == "t1" { studio.fleetCollection = .t1 }
                if let m = env["GS_MACHINE"] { deviceId = m }
                if let tStr = env["GS_TAB"], let tv = Int(tStr) { tab = tv }
            }
            #endif
        }
    }
}
