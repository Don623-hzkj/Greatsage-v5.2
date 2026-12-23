import SwiftUI
import UniformTypeIdentifiers

struct FleetView: View {
    @ObservedObject var studio: Studio
    @State private var openDevice = "ITER"
    @State private var t1Device = "T1P_037"
    @State private var episode = 0
    @State private var tab = 1 // Launch onto the 21-device atlas so all 21 tokamaks are immediately laid out
    @State private var frame = 25
    @State private var chosen = 0
    @State private var volume = false
    @State private var drafts = [String: D6Placement]()
    @State private var archive = true
    @State private var ring = D6Ring(probes: 48, loops: 14, inset: 3.0, jitter: 4.0, seed: 42, searchPercent: 12)
    @State private var generating = false
    @State private var busy = false
    @State private var error: String?
    @State private var audit: FleetAudit?
    @State private var showSurface = true
    @State private var showStructures = true
    @State private var focusWarnings = true
    @State private var detail = false
    @State private var debugSet = false

    var collection: FleetCollection { studio.fleetCollection }
    var isOpen: Bool { collection == .open21 }
    var catalog: D6Catalog { isOpen ? studio.openFleet : studio.fleet }
    var lang: AppLanguage { studio.lang }
    var t: (String, String, String, String) -> String { lang.t }

    var device: String {
        get { isOpen ? openDevice : t1Device }
        nonmutating set {
            if isOpen { openDevice = newValue } else { t1Device = newValue }
        }
    }
    var deviceBinding: Binding<String> {
        Binding(
            get: { isOpen ? openDevice : t1Device },
            set: { new in
                if isOpen { openDevice = new } else { t1Device = new }
                chosen = 0
                archive = drafts["\(collection.rawValue)-\(new)-\(episode)"] == nil
            }
        )
    }

    var machine: D6Machine { catalog.find(device) ?? catalog.devices[0] }
    var source: D6Episode { machine.episodes[min(episode, machine.episodes.count - 1)] }
    var key: String { "\(collection.rawValue)-\(machine.id)-\(episode)" }
    var plan: D6Placement { drafts[key] ?? D6Placement(machine, episode) }
    var original: Bool { plan.sensors == source.sensors }
    var isArchive: Bool { original && archive }
    var selected: Int { max(0, min(chosen, plan.sensors.count - 1)) }
    var sensor: D6Point { plan.sensors[selected] }

    var staticRecord: GSData? {
        let dict = studio.lab.bundle[isOpen ? "staticOpen21" : "staticT1"] as? [String: GSData]
        return dict?[machine.id]
    }
    var contours: [[[Double]]] {
        showSurface ? (staticRecord?["contours"] as? [[[Double]]] ?? []) : []
    }
    var axisPoint: [Double]? {
        showSurface ? (staticRecord?["axis"] as? [Double]) : nil
    }

    var hudText: String {
        let m = machine
        var parts = [m.id]
        if let r0 = m.r0 { parts.append(String(format: "R₀ %.2fm", r0)) }
        parts.append(String(format: "%.0f kA", m.ip))
        if let bt = m.bt { parts.append(String(format: "%.2f T", bt)) }
        if let f = catalog.fields.sampleFrame(m.id, frame: frame, r: sensor.r, z: sensor.z) {
            let bp = hypot(f.br, f.bz)
            parts.append(String(format: "ψ %.3g · |Bp| %.3g mT", f.psi, bp * 1000))
        }
        return parts.joined(separator: "  ·  ")
    }

    func switchCollection(_ next: FleetCollection) {
        guard next != studio.fleetCollection else { return }
        studio.fleetCollection = next
        episode = 0
        chosen = 0
        let devId = next == .open21 ? openDevice : t1Device
        archive = drafts["\(next.rawValue)-\(devId)-0"] == nil
    }

    func select(_ id: String, _ ep: Int) {
        guard let d = catalog.find(id), d.episodes.indices.contains(ep) else { return }
        device = id; episode = ep; chosen = 0; tab = 0
        archive = drafts["\(collection.rawValue)-\(id)-\(ep)"] == nil
        // Real tokamak published sensors are recessed behind first-wall tiles; keep display clean by default
        focusWarnings = !(d.isOpen && d.episodes[ep].style.hasPrefix("Open"))
    }

    func stepDevice(_ delta: Int) {
        let list = catalog.devices
        guard let idx = list.firstIndex(where: { $0.id == machine.id }) else { return }
        let next = list[(idx + delta + list.count) % list.count]
        select(next.id, 0)
    }

    func install(_ p: D6Placement) {
        drafts[key] = p; chosen = 0; archive = false
    }

    func move(_ i: Int, _ point: D6Point) {
        var p = plan
        guard p.sensors.indices.contains(i) else { return }
        guard catalog.read(p.machine, point) != nil else {
            self.error = t("Outside the device field grid.", "超出装置磁通场网格范围。", "場の計算格子範囲外です。", "장치 자기장 격자 범위를 벗어났습니다.")
            return
        }
        if p.sensors[i] == point { return }
        p.sensors[i] = point
        if !p.recipe.hasSuffix(" + edit") { p.recipe = String(p.recipe.prefix(160)) + " + edit" }
        drafts[key] = p; archive = false
    }

    func addSensor(probe: Bool) {
        var p = plan
        let cur = sensor
        let wR = machine.wall.map { $0[0] }
        let span = max(0.2, (wR.max() ?? 1) - (wR.min() ?? 0))
        let offset = 0.03 * span
        var nr = cur.r, nz = cur.z + offset
        if catalog.read(machine.id, D6Point(r: nr, z: nz, angle: probe ? 0 : nil)) == nil {
            nr = cur.r; nz = cur.z - offset
        }
        let ang: Double? = probe ? D6Ring.tangentAngle(machine, r: nr, z: nz) : nil
        let newPt = D6Point(r: nr, z: nz, angle: ang)
        guard catalog.read(machine.id, newPt) != nil else {
            error = t("Cannot place sensor outside field grid.", "新测点超出场网格范围。", "格子外には配置できません。", "격자 밖에 배치할 수 없습니다.")
            return
        }
        if probe {
            let insertAt = p.n
            p.sensors.insert(newPt, at: insertAt)
            chosen = insertAt
        } else {
            p.sensors.append(newPt)
            chosen = p.sensors.count - 1
        }
        if !p.recipe.hasSuffix(" + edit") { p.recipe = String(p.recipe.prefix(160)) + " + edit" }
        drafts[key] = p; archive = false
    }

    func removeSelectedSensor() {
        var p = plan
        guard p.sensors.count > 1, p.sensors.indices.contains(selected) else { return }
        p.sensors.remove(at: selected)
        chosen = max(0, min(selected, p.sensors.count - 1))
        if !p.recipe.hasSuffix(" + edit") { p.recipe = String(p.recipe.prefix(160)) + " + edit" }
        drafts[key] = p; archive = false
    }

    func reset() {
        drafts.removeValue(forKey: key); chosen = 0; archive = true
    }

    func importPlan() {
        let panel = NSOpenPanel(); panel.allowedContentTypes = [.json]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            guard let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize, size <= 500000 else { throw GSFailure("size") }
            let value = try JSONDecoder().decode(D6Placement.self, from: Data(contentsOf: url))
            guard let d = catalog.find(value.machine), value.validate(d, catalog.fields) else { throw GSFailure("layout") }
            select(value.machine, value.episode); install(value)
        } catch {
            self.error = t("Invalid layout format, field bounds or source ID.", "布局格式、坐标范围或源文件标识不匹配。", "配置形式、座標範囲または元データが不正です。", "배치 형식, 좌표 범위 또는 원본을 확인하세요.")
        }
    }

    func exportPlan() {
        do {
            let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]
            studio.saveData(try enc.encode(plan), "\(machine.id)-ep0\(episode)-layout.json")
        } catch { studio.saveError() }
    }

    func exportCSV(_ batch: Bool) {
        let engine = catalog
        let originalData = isArchive
        let plans = batch ? engine.devices.flatMap { d in d.episodes.indices.map { i in D6Placement(d, i) } } : [plan]
        let prefix = isOpen ? "Open21" : "D6"
        let label = batch ? "\(prefix)-all-\(plans.count)" : "\(machine.id)-ep0\(episode)-\(originalData ? prefix : "grid")"
        busy = true
        Task {
            do {
                let data = try await Task.detached(priority: .userInitiated) {
                    try engine.csv(plans, archive: batch || originalData)
                }.value
                studio.saveData(data, label + ".csv")
            } catch { studio.saveError() }
            busy = false
        }
    }

    func saveRingBatch() {
        let g = ring, lib = catalog
        let prefix = isOpen ? "Open21-21" : "T1-10"
        busy = true
        Task {
            do {
                let data = try await Task.detached(priority: .userInitiated) {
                    let run = lib.devices.map { g.make($0, episode: 0) }
                    return try lib.csv(run)
                }.value
                studio.saveData(data, "\(prefix)-grid-BP\(g.probes)-FL\(g.loops)-s\(g.seed).csv")
            } catch { studio.saveError() }
            busy = false
        }
    }

    var toolbar: some View {
        HStack(spacing: 10) {
            Picker("", selection: Binding(get: { studio.fleetCollection }, set: { switchCollection($0) })) {
                Text(t("21 synthetic models", "合成 21 装置", "模擬 21 装置", "모의 21대")).tag(FleetCollection.open21)
                Text(t("T1 Virtual 10", "T1 虚拟 10", "T1 仮想 10", "T1 가상 10")).tag(FleetCollection.t1)
            }.labelsHidden().pickerStyle(.segmented).fixedSize()

            Divider().frame(height: 20)

            Picker("", selection: $tab) {
                Text(isOpen ? t("21 Atlas", "21 装置全景", "21 装置図譜", "21대 도감") : t("30 layouts", "30 套总览", "全 30 配置", "배치 30개")).tag(1)
                Text(t("Layout & Sim", "布设与仿真", "配置と計算", "배치와 모의")).tag(0)
                Text(t("Six diagnostics", "跨装置六诊断", "6 種の診断比較", "진단 6종 비교")).tag(2)
            }.labelsHidden().pickerStyle(.segmented).fixedSize()

            Spacer()

            if tab == 0 {
                Button { importPlan() } label: { Label(t("Load", "载入布局", "開く", "열기"), systemImage: "folder") }
                Button { exportPlan() } label: { Label(t("Save", "保存布局", "保存", "저장"), systemImage: "square.and.arrow.down") }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
            }
            if tab != 2 {
                Menu {
                    if tab == 0 {
                        Button(isArchive ? t("Selected layout · archive", "本套归档读数", "選択配置（基準）", "선택 배치") : t("Selected layout · spline", "网格近似 · 本套读数", "格子近似 · 選択配置", "격자 근사 · 선택 배치")) {
                            exportCSV(false)
                        }
                    }
                    Button(isOpen
                           ? t("Open-21 · All 63 layouts", "合成 21 台 · 全部 63 套读数", "模擬 21 装置 · 全 63 配置", "모의 21대 · 전체 63 배치")
                           : t("D6 · All 30 layouts", "D6 · 全部 30 套原始读数", "D6 · 全 30 配置", "D6 · 배치 30개")) {
                        exportCSV(true)
                    }
                    if tab == 0 {
                        Button(isOpen
                               ? t("Same ring recipe on all 21 devices…", "全部 21 台同方案批算…", "全 21 装置で一括計算…", "21대 일괄 계산…")
                               : t("Grid · Same recipe on 10 devices…", "网格近似 · 十台同方案批算…", "格子近似 · 10 装置で一括計算…", "격자 근사 · 장치 10대 일괄 계산…")) {
                            generating = true
                        }
                    }
                } label: { Label(busy ? "…" : "CSV", systemImage: "square.and.arrow.up") }.fixedSize().disabled(busy)
            }
        }.padding(.horizontal, 17).padding(.vertical, 10).background(Color.white)
    }

    func episodeName(_ i: Int) -> String {
        let mark = drafts["\(collection.rawValue)-\(machine.id)-\(i)"] == nil ? "" : " •"
        if isOpen {
            return episodeShortLabel(machine.episodes[i].style, i, lang) + mark
        }
        return "EP0\(i)  \(machine.episodes[i].style.prefix(2))\(mark)"
    }

    var controls: some View {
        HStack(spacing: 9) {
            HStack(spacing: 4) {
                Button { stepDevice(-1) } label: { Image(systemName: "chevron.left") }
                    .help(t("Previous device", "上一台装置", "前の装置", "이전 장치"))
                Picker("", selection: Binding(get: { machine.id }, set: { select($0, 0) })) {
                    if isOpen {
                        ForEach(["Large / SC", "Conventional", "Spherical"], id: \.self) { fam in
                            Section(familyTitle(fam, lang)) {
                                ForEach(catalog.devices.filter { $0.route == fam }) { d in
                                    Text("\(d.id)  ·  R₀ \(String(format: "%.2f", d.r0 ?? 0))m  ·  \(Int(d.ip)) kA  ·  \(String(format: "%.2f", d.bt ?? 0))T").tag(d.id)
                                }
                            }
                        }
                    } else {
                        ForEach(catalog.devices) { d in Text("\(d.id)  ·  \(d.route)  ·  \(Int(d.ip)) kA").tag(d.id) }
                    }
                }.labelsHidden().frame(width: isOpen ? 310 : 245)
                Button { stepDevice(1) } label: { Image(systemName: "chevron.right") }
                    .help(t("Next device", "下一台装置", "次の装置", "다음 장치"))
            }

            Picker("", selection: Binding(get: { episode }, set: { select(machine.id, $0) })) {
                ForEach(0..<machine.episodes.count, id: \.self) { i in
                    Text(episodeName(i)).tag(i)
                }
            }.labelsHidden().pickerStyle(.segmented).fixedSize()

            Spacer()

            Button {
                studio.invertDevice = machine.id
                studio.navigate("invert")
            } label: {
                Label(t("Invert", "逆向反演", "逆解析", "역해석"), systemImage: "arrow.triangle.2.circlepath.circle")
            }
            Button { generating = true } label: {
                Label(t("Generate ring", "批量布点", "一括配置", "일괄 배치"), systemImage: "circle.dotted")
            }.buttonStyle(.borderedProminent)
            Button { reset() } label: {
                Label(t("Reset", "还原", "復元", "복원"), systemImage: "arrow.counterclockwise")
            }.disabled(drafts[key] == nil && archive)
        }.controlSize(.large)
    }

    func tag(_ color: Color, _ text: String) -> some View {
        HStack(spacing: 4) { Circle().fill(color).frame(width: 7, height: 7); Text(text) }.font(.system(size: 11, weight: .medium))
    }

    var visual: some View {
        let points = plan.sensors
        let n = plan.n
        let surface = contours
        let warns = focusWarnings ? audit?.conflicts ?? [] : []
        return VStack(spacing: 10) {
            HStack(spacing: 10) {
                Picker("", selection: $volume) { Text("R–Z").tag(false); Text("3D").tag(true) }
                    .labelsHidden().pickerStyle(.segmented).fixedSize()
                if isOpen, let src = machine.source {
                    Text(src).font(.system(size: 11, weight: .medium))
                        .foregroundStyle(familyColor(machine.route))
                        .padding(.horizontal, 7).padding(.vertical, 3)
                        .background(familyColor(machine.route).opacity(0.10), in: RoundedRectangle(cornerRadius: 4))
                }
                Spacer()
                Toggle(t("Surfaces", "磁面", "磁気面", "자기면"), isOn: $showSurface)
                if !volume {
                    Toggle(t("Structures", "线圈/结构", "構造", "구조"), isOn: $showStructures)
                    Toggle(t("Flags", "标出冲突", "警告", "충돌"), isOn: $focusWarnings)
                }
            }.font(.callout)

            Group {
                if volume {
                    FleetScene(
                        lang: lang,
                        wall: machine.wall,
                        vessels: machine.vesselPolys,
                        coils: machine.coils,
                        probes: points.prefix(n).map(\.rz),
                        loops: points.dropFirst(n).map(\.rz),
                        selected: sensor.rz,
                        boundary: surface.first ?? []
                    )
                } else {
                    FleetPlot(
                        machine: machine,
                        sensors: points,
                        contours: surface,
                        axisPoint: axisPoint,
                        conflicts: warns,
                        selected: selected,
                        showStructures: showStructures,
                        hudText: hudText,
                        onSelect: { chosen = $0 },
                        move: { j, r, z in
                            guard points.indices.contains(j) else { return }
                            var p = points[j]; p.r = r; p.z = z; move(j, p)
                        }
                    )
                }
            }.frame(maxWidth: .infinity, minHeight: 402, maxHeight: .infinity)

            HStack(spacing: 12) {
                tag(fleetOrange, t("Probes", "磁探针", "プローブ", "탐침") + "  \(n)")
                tag(fleetYellow, t("Loops", "磁通环", "磁束環", "루프") + "  \(points.count - n)")
                tag(.purple, t("Coils", "线圈", "巻線", "코일") + "  \(machine.windings)")
                if !machine.vesselPolys.isEmpty {
                    tag(fleetCyan, t("Vessels", "真空室", "容器", "용기") + "  \(machine.vesselPolys.count)")
                }
                Spacer(minLength: 0)
                if !volume { tag(.red, t("Review", "待核查", "要確認", "검토") + "  \(audit?.conflicts.count ?? 0)") }
            }.lineLimit(1).minimumScaleFactor(0.8)

            Text(volume
                 ? t("Drag to orbit · Scroll to zoom · Double-click to reset", "拖动旋转 · 滚动缩放 · 双击复位", "ドラッグで回転 · スクロールで拡大 · ダブルクリックで復元", "드래그 회전 · 스크롤 확대 · 이중 클릭 초기화")
                 : t("Select or drag a sensor · White line indicates the sensing direction", "单击或拖动测点 · 白线为探针敏感方向", "測定点を選択・移動 · 白線は感度方向", "측정점 선택 또는 이동 · 흰 선은 감지 방향"))
                .font(.caption).foregroundStyle(gsMuted)
        }.gsCard(12)
    }

    func editor(_ name: String, _ value: Double, _ update: @escaping (Double) -> Void) -> some View {
        D6Coordinate(label: name, value: value, apply: update)
    }

    private var placement: some View {
        let current = plan
        let n = current.n
        let j = selected
        let p = current.sensors[j]
        return VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 6) {
                Text(t("Sensor", "测量通道", "チャンネル", "측정 채널")).font(.headline)
                Spacer()
                Button { chosen = max(0, selected - 1) } label: { Image(systemName: "chevron.left") }.disabled(j == 0)
                Picker("", selection: $chosen) {
                    ForEach(current.sensors.indices, id: \.self) { k in
                        Text(current.label(k)).tag(k)
                    }
                }.labelsHidden().frame(width: 102)
                Button { chosen = min(current.sensors.count - 1, selected + 1) } label: { Image(systemName: "chevron.right") }.disabled(j == current.sensors.count - 1)
                if n > 0 && current.sensors.count > n {
                    Button { chosen = (j < n ? n : 0) } label: { Text(j < n ? "→ FL" : "→ BP") }
                        .help(t("Switch sensor type", "切换探针与磁通环", "センサー種別切替", "센서 유형 전환"))
                }
            }
            HStack {
                editor("R / m", p.r) { x in var q = p; q.r = x; move(j, q) }
                editor("Z / m", p.z) { x in var q = p; q.z = x; move(j, q) }
                if let a = p.angle {
                    editor("θ / °", a * 180 / Double.pi) { x in var q = p; q.angle = x.truncatingRemainder(dividingBy: 360) * Double.pi / 180; move(j, q) }
                }
            }.id(key + "-\(j)").monospacedDigit()

            HStack(spacing: 6) {
                if let angle = p.angle {
                    Slider(value: Binding(get: { atan2(sin(angle), cos(angle)) }, set: { v in
                        if abs(atan2(sin(angle), cos(angle)) - v) > 1e-9 { var q = p; q.angle = v; move(j, q) }
                    }), in: (-Double.pi)...Double.pi).controlSize(.small)
                    Button("Bᵣ") { var q = p; q.angle = 0; move(j, q) }
                    Button("Bᶻ") { var q = p; q.angle = Double.pi / 2; move(j, q) }
                    Button(t("Tan", "切向", "接線", "접선")) {
                        var q = p; q.angle = D6Ring.tangentAngle(machine, r: q.r, z: q.z); move(j, q)
                    }.help(t("Align tangent to nearest first-wall segment", "沿最近壁面切向对齐", "最寄り壁面の接線方向に揃える", "가장 가까운 벽 접선 방향으로 정렬"))
                } else {
                    Spacer()
                }
            }.controlSize(.small)

            HStack(spacing: 6) {
                Button { addSensor(probe: true) } label: { Label(t("+ Probe", "+ 磁探针", "+ プローブ", "+ 탐침"), systemImage: "plus.circle") }
                Button { addSensor(probe: false) } label: { Label(t("+ Loop", "+ 磁通环", "+ 磁束環", "+ 루프"), systemImage: "plus.square") }
                Spacer()
                Button(role: .destructive) { removeSelectedSensor() } label: {
                    Image(systemName: "trash")
                }.disabled(current.sensors.count <= 1)
                    .help(t("Remove selected sensor", "删除当前测点", "選択センサーを削除", "선택 센서 삭제"))
            }.controlSize(.small)

            Text(current.generated ? current.recipe : ((isOpen ? "Open-21  ·  " : "D6  ·  ") + source.style + "   /   " + source.seed))
                .font(.system(size: 10.5, design: .monospaced)).lineLimit(1).minimumScaleFactor(0.75)
                .foregroundStyle(gsMuted).textSelection(.enabled)
        }.gsCard(13)
    }

    private var signal: some View {
        let p = sensor
        let e = source
        let j = selected
        let raw = isArchive
        let start = e.sensors.indices.contains(j) && !plan.generated && e.sensors[j].isProbe == p.isProbe ? e.sensors[j] : nil
        let old = (!raw && p != start) ? start.flatMap { catalog.read(machine.id, $0) } : nil
        let y = raw ? e.signals[j] : catalog.read(machine.id, p)
        let scale: Double = p.isProbe ? 1000 : 1
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                if !isOpen {
                    Picker("", selection: $archive) {
                        Text(t("D6 archive", "D6 原始归档", "D6 記録", "D6 기록")).tag(true)
                        Text(t("Grid preview", "网格近似", "格子近似", "격자 근사")).tag(false)
                    }.pickerStyle(.segmented).labelsHidden().disabled(!original).fixedSize()
                } else {
                    Label(t("Free-Boundary MHD", "自由边界 MHD 仿真", "自由境界 MHD", "자유경계 MHD"), systemImage: "waveform.path.ecg")
                        .font(.system(size: 11.5, weight: .semibold)).foregroundStyle(gsAccent)
                }
                Spacer(minLength: 1)
                Text("0–200 ms  ·  Δt 4 ms").font(.caption).foregroundStyle(gsMuted)
            }
            if let y {
                FleetTrace(lang: lang, name: plan.label(j), unit: p.isProbe ? "mT" : "Wb/rad", readings: y.map { $0 * scale },
                           baseline: old?.map { $0 * scale }, frame: $frame)
            }
            if isOpen {
                Text(t("51-frame Lackner free-boundary Grad-Shafranov pulse on analytic geometry. Drag or rotate any sensor to see live B·n / ψ response.",
                       "基于本机参数化几何求解的 51 帧自由边界 Grad-Shafranov 放电脉冲。拖动或旋转任意探针/磁通环可实时查看 B·n 与 ψ 波形变化。",
                       "パラメトリック形状で解いた 51 時点の自由境界 Grad-Shafranov パルス。センサーの移動・回転で応答を即時確認できます。",
                       "합성 장치 형상에서 계산한 51프레임 자유경계 Grad-Shafranov 펄스입니다. 센서를 이동·회전해 실시간 응답을 확인하세요."))
                    .font(.caption).foregroundStyle(gsMuted)
            } else if raw {
                Text(t("Original D6 synthetic signal. Moving a sensor switches to the 33 × 65 grid.",
                       "D6 原始合成信号。移动或旋转测点后，切换到 33 × 65 网格近似。",
                       "D6 合成信号。測定点の移動や回転で 33 × 65 格子に切り替わります。",
                       "D6 합성 신호. 이동 또는 회전 시 33 × 65 격자로 변경됩니다.")).font(.caption).foregroundStyle(gsMuted)
            } else {
                Text(t("Pilot ψ spline · Compare positions only within this grid. Not a D6 replay.",
                       "试点 ψ 样条近似 · 只作同网格布点比较，与 D6 原始算子有差异。",
                       "試験用 ψ 格子内の位置比較専用。D6 の演算とは異なります。",
                       "시험 ψ 격자 안에서 위치 비교에만 사용하세요. D6과 다릅니다.")).font(.caption).foregroundStyle(fleetWarning)
            }
            if machine.id == "T1P_081" {
                Text(t("081 · Grid vs D6 relative L₂ exceeds 100% for both sensor types.",
                       "081 的网格近似对 D6 的两类相对 L₂ 偏差均超过 100%。",
                       "081 の格子と D6 の相対差は両種とも 100% 超。",
                       "081의 두 센서 모두 격자와 D6 간 상대 오차가 100%를 초과합니다.")).font(.caption.bold()).foregroundStyle(fleetWarning)
            }
        }.gsCard(13)
    }

    private func measure(_ label: String, _ value: String, _ warn: Bool) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.system(size: 10.5, weight: .medium)).foregroundStyle(gsMuted)
            Text(value).font(.system(size: 15, weight: .semibold, design: .rounded)).foregroundStyle(warn ? fleetWarning : gsAccent)
        }.frame(maxWidth: .infinity, alignment: .leading).lineLimit(1).minimumScaleFactor(0.7)
    }

    private var checks: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Text(t("Geometry checks", "几何核查", "形状チェック", "기하 검사")).font(.headline)
                Spacer()
                if let a = audit, !a.conflicts.isEmpty {
                    Button(t("Next flag", "下一处冲突", "次の警告", "다음 경고")) {
                        let list = a.conflicts.sorted()
                        chosen = list.first(where: { $0 > selected }) ?? list[0]; focusWarnings = true; volume = false
                    }.controlSize(.small)
                }
            }
            if let a = audit {
                HStack(spacing: 6) {
                    measure("K1  LCFS", a.k1.map { String($0) } ?? "—", (a.k1 ?? 1) > 0)
                    measure("K2  " + t("Solid", "结构", "構造", "구조"), String(a.k2), a.k2 > 0)
                    measure("K3  <20 mm", String(a.k3), a.k3 > 0)
                    measure("K4  " + t("Gap", "角缺口", "角間隔", "간격"), gsNumber(a.gap, 1) + "°", a.k4 > 0 || a.gap > 30)
                    measure("K5  " + t("Wall", "壁外", "壁外", "벽외"), String(a.k5), a.k5 > 0)
                }
                Text(t("Min. spacing", "同类最小间距", "最小間隔", "최소 간격") + " " + gsNumber(a.spacing * 1000, 1) + " mm    ·    " + t("Empty bins", "空箱", "空区間", "빈 구간") + " \(a.k4)/24    ·    LCFS × \(machine.boundaries.count)")
                    .font(.caption).foregroundStyle(gsMuted)
                DisclosureGroup(t("How to interpret checks", "核查口径", "判定基準", "검사 기준"), isExpanded: $detail) {
                    Text(t("K1 flags points inside or within 20 mm of sampled LCFS boundaries. K2 counts points on or in conductors. K3 counts close same-type pairs. K4 checks 24-sector poloidal coverage. K5 checks the first-wall boundary (note: real tokamak published sensors are often mounted recessed behind first-wall tiles).",
                           "K1 检查位于 LCFS 内侧或距离不足 20 mm 的点。K2 查测点与导体相交。K3 统计同类过近点对。K4 检查 24 分区极向覆盖。K5 按第一壁轮廓检查越壁（注：真实开源装置的磁探针与磁通环通常嵌入式安装在第一壁瓦片后方/真空室壁上，因此原始布设常触发 K5）。",
                           "K1 は LCFS 内部・20 mm 未満、K2 は導体交差、K3 は同種近接ペア、K4 は極向分布、K5 は第一壁外を判定します（実装置の公開センサーは第一壁背後に設置されることが多く K5 に計上されます）。",
                           "K1은 LCFS 내부·20 mm 이내, K2 도체 교차, K3 근접 쌍, K4 극방향 분포, K5 제1벽 외부를 검사합니다(실제 공개 센서는 제1벽 뒤편에 설치되어 K5에 표시될 수 있습니다).")).fixedSize(horizontal: false, vertical: true)
                }.font(.caption).foregroundStyle(gsMuted)
            } else { ProgressView().controlSize(.small) }
        }.gsCard(13)
    }

    var generator: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(t("Arc-length layout", "沿第一壁批量布点", "弧長で一括配置", "호 길이 기반 배치")).font(.title2.bold())
            Text(t("Sample the first wall at equal arc lengths and offset along the inward normal. Jitter applies to sensing angles. Auto-clearance avoids coils, structures and plasma LCFS.",
                   "沿第一壁/限位器等弧长取点，再沿内法向偏置，并自动避让线圈、被动结构及等离子体 LCFS。",
                   "第一壁上の等弧長点を内向きに移動し、コイル・構造物・LCFS との干渉を自動回避します。",
                   "제1벽 등간격 호 길이를 따라 안쪽으로 배치하며 코일·구조물·LCFS 간섭을 자동 회피합니다.")).fixedSize(horizontal: false, vertical: true).foregroundStyle(gsMuted)
            Stepper(t("Probes", "磁探针", "プローブ", "탐침") + "   \(ring.probes)", value: $ring.probes, in: 12...120)
            Stepper(t("Flux loops", "磁通环", "磁束環", "루프") + "   \(ring.loops)", value: $ring.loops, in: 4...32)
            Stepper(t("Inset / width", "内偏置 / 装置宽度", "内側距離 / 幅", "오프셋 / 폭") + "   " + gsNumber(ring.inset, 1) + " %", value: $ring.inset, in: 2...8, step: 0.5)
            Stepper(t("Angular jitter", "方向抖动", "角度変動", "각도 변동") + "   ±" + gsNumber(ring.jitter, 0) + "°", value: $ring.jitter, in: 0...10, step: 1)
            Stepper(t("Seed", "随机种子", "乱数シード", "난수 시드") + "   \(ring.seed)", value: $ring.seed, in: 0...99999)
            Stepper(t("Clearance search / width", "避让搜索半径 / 装置宽度", "移動上限 / 幅", "이동 범위 / 폭") + "   \(ring.searchPercent) %", value: $ring.searchPercent, in: 0...15)
            Divider()
            Text(isOpen
                 ? t("Batch CSV applies the same rule across all 21 synthetic models and evaluates 51-frame MHD waveforms.",
                     "批算 CSV 将同一布设规则应用于全部 21 台合成托卡马克，并计算每路传感器 0–200 ms MHD 波形。",
                     "一括 CSV は模擬 21 装置すべてに同一規則を適用し、51 時点の MHD 波形を出力します。",
                     "일괄 CSV는 모의 21대 전체에 동일 규칙을 적용해 51프레임 MHD 파형을 계산합니다.")
                 : t("Batch CSV uses the same settings on ten individual contours. All curves use the pilot grid.",
                     "批算 CSV 在十台各自的轮廓上使用同一组参数，读数采用试点网格近似。",
                     "一括 CSV は 10 装置に同じ設定を適用し試験格子で計算します。",
                     "일괄 CSV는 각 장치에 같은 설정으로 시험 격자를 사용합니다.")).font(.callout).foregroundStyle(gsMuted).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button(t("Cancel", "取消", "キャンセル", "취소")) { generating = false }.keyboardShortcut(.cancelAction)
                Spacer()
                Button(isOpen
                       ? t("All 21 devices · CSV", "21 台批算 · CSV", "全 21 装置 · CSV", "21대 일괄 · CSV")
                       : t("10 devices · CSV", "十台批算 · CSV", "10 装置 · CSV", "장치 10대 · CSV")) {
                    generating = false; saveRingBatch()
                }.disabled(busy)
                Button(t("Apply", "应用到本机", "適用", "적용") + "  " + machine.id) {
                    install(ring.make(machine, episode: episode)); generating = false
                }.keyboardShortcut(.defaultAction)
            }
        }.monospacedDigit().frame(width: 470).padding(24).tint(gsAccent)
    }

    private var bench: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: 13) {
                    controls
                    HStack(alignment: .top, spacing: 14) {
                        visual.frame(height: max(610, proxy.size.height - 88))
                        VStack(spacing: 11) { placement; signal; checks }
                            .frame(width: max(424, proxy.size.width * 0.445))
                    }
                }.padding(16)
            }
        }.task(id: "\(collection.rawValue)-\(plan.key)-\(plan.sensors.count)-\(plan.recipe)") {
            let d = machine, p = plan
            audit = nil
            try? await Task.sleep(nanoseconds: 55_000_000)
            if Task.isCancelled { return }
            let v = await Task.detached(priority: .userInitiated) { FleetAudit(machine: d, sensors: p.sensors) }.value
            if !Task.isCancelled { audit = v }
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            toolbar
            Divider()
            switch tab {
            case 1: FleetOverview(lang: lang, catalog: catalog, open: select)
            case 2: FleetPhysics(lang: lang, lab: studio.lab, collection: collection, device: deviceBinding, input: studio.params)
            default: bench
            }
        }.foregroundStyle(gsInk).frame(maxWidth: .infinity, maxHeight: .infinity).background(gsPaper)
        .sheet(isPresented: $generating) { generator }
        .alert("Greatsage", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) { Button("OK") { error = nil } } message: { Text(error ?? "") }
        .onAppear {
            #if GS_CAPTURE
            if studio.preview && !debugSet {
                debugSet = true
                let env = ProcessInfo.processInfo.environment
                if let col = env["GS_COLLECTION"] {
                    studio.fleetCollection = col == "t1" ? .t1 : .open21
                } else if let m = env["GS_MACHINE"], m.hasPrefix("T1P_") {
                    studio.fleetCollection = .t1
                }
                let targetDev = env["GS_MACHINE"] ?? (isOpen ? openDevice : t1Device)
                select(targetDev, Int(env["GS_EP"] ?? "") ?? 0)
                if let tStr = env["GS_TAB"], let tv = Int(tStr) { tab = tv }
                volume = env["GS_VOLUME"] == "1"
                if env["GS_RING"] == "1" { install(ring.make(machine, episode: episode)) }
                if env["GS_EDIT"] == "1" { var point = sensor; point.angle = Double.pi / 2; move(0, point) }
            }
            #endif
        }
    }
}

// Bind edited text, not the formatted value. AppKit can focus the first field
// on launch and formatting must never round or change an archived coordinate.
private struct D6Coordinate: View {
    let label: String
    let value: Double
    let apply: (Double) -> Void
    @State private var draft: String?
    @FocusState private var focus: Bool
    func commit() {
        guard let raw = draft else { return }
        draft = nil
        if let x = Double(raw.replacingOccurrences(of: ",", with: ".")), x.isFinite, x != value { apply(x) }
    }
    var body: some View {
        HStack(spacing: 4) {
            Text(label).font(.caption).foregroundStyle(gsMuted)
            TextField(label, text: Binding(get: { draft ?? String(format: "%.6f", value) }, set: { draft = $0 }))
                .labelsHidden().textFieldStyle(.roundedBorder).multilineTextAlignment(.trailing)
                .focused($focus).onSubmit { commit(); focus = false }
                .onChange(of: focus) { _, f in if !f { commit() } }
                .onChange(of: value) { _, _ in draft = nil }
        }
    }
}
