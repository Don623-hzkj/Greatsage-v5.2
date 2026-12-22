import SwiftUI
import UniformTypeIdentifiers

private struct StaticRequest: Equatable {
    let id: String
    let catalog: String
    let nominal: Bool
    let params: GSParams
}

private struct StaticResult: Identifiable {
    let id: String
    let family: String
    let signal: GSData
    let axis: [Double], radii: [Double]
    let ip: Double, field: Double, paxis: Double, sampleZ: Double, residual: Double
    let bt: Double?, r0: Double?
    let metrics: [String: Double]
    var warning: Bool { !(signal["warning"] as? String ?? "").isEmpty }
    var localR: Double? { signal["R_m"] as? Double }
    var bins: Int { (signal["x"] as? [Double])?.count ?? 0 }

    init(_ data: GSData) throws {
        guard let name = data["device"] as? String, let coords = data["axis"] as? [Double], coords.count == 2,
              let points = data["points"] as? [Double], points.count == 6, let z = data["sampleZ"] as? Double,
              let current = data["ip"] as? Double, let f = data["fvac"] as? Double, let p = data["paxis"] as? Double,
              let error = data["residual"] as? Double, let values = data["metrics"] as? [GSData] else { throw GSFailure("Static frame") }
        id = name; family = data["family"] as? String ?? ""; signal = data; axis = coords; radii = points
        ip = current; field = f; paxis = p; sampleZ = z; residual = error
        bt = data["bt"] as? Double; r0 = data["r0_ref"] as? Double
        var pairs = [String: Double]()
        for m in values {
            if let k = m["label"] as? String, let v = m["value"] as? Double { pairs[k] = v }
        }
        metrics = pairs
    }
}

private func fpFormat(_ value: Double?, _ precision: Int = 5) -> String {
    guard let value, value.isFinite else { return "—" }
    return String(format: "%.*g", precision, value)
}

// Use the selected equilibrium's own contours. R-Z coordinates are never
// translated into a common display grid for the physical forward model.
private struct StaticCrossSection: View {
    let contours: [[[Double]]]
    let row: StaticResult
    let channel: Int
    var body: some View {
        Canvas { context, size in
            let vertices = contours.flatMap { $0 }.filter { $0.count >= 2 }
            let r = vertices.map { $0[0] }, z = vertices.map { $0[1] }
            guard let x0 = r.min(), let x1 = r.max(), let y0 = z.min(), let y1 = z.max(), x1 > x0, y1 > y0 else { return }
            let scale = min((size.width - 12) / (x1 - x0), (size.height - 16) / (y1 - y0))
            func xy(_ x: Double, _ y: Double) -> CGPoint {
                CGPoint(x: size.width * 0.5 + scale * (x - (x0 + x1) * 0.5), y: size.height * 0.5 - scale * (y - (y0 + y1) * 0.5))
            }
            for section in contours where section.count >= 3 {
                var path = Path()
                path.addLines(section.filter { $0.count >= 2 }.map { xy($0[0], $0[1]) })
                path.closeSubpath()
                context.fill(path, with: .color(gsAccent.opacity(0.15)))
                context.stroke(path, with: .color(gsAccent.opacity(0.62)), lineWidth: 0.75)
            }
            func marker(_ r: Double, _ z: Double, _ active: Bool) {
                let p = xy(r, z), rad: CGFloat = active ? 3.9 : 2.3
                let dot = Path(ellipseIn: CGRect(x: p.x - rad, y: p.y - rad, width: rad * 2, height: rad * 2))
                context.fill(dot, with: .color(active ? Color.orange : gsInk))
                context.stroke(dot, with: .color(.white), lineWidth: 1)
            }
            if let selected = row.localR {
                for point in row.radii { marker(point, row.sampleZ, point == selected) }
            } else if let bins = row.signal["radius_m"] as? [Double], bins.indices.contains(channel) {
                marker(bins[channel], row.sampleZ, true)
            } else if let rays = row.signal["channels"] as? [GSData], rays.indices.contains(channel),
                      let angle = rays[channel]["normal_deg"] as? Double, let q = rays[channel]["offset_m"] as? Double {
                let a = angle * Double.pi / 180, c = cos(a), s = sin(a)
                var line = Path()
                let extent = 2 * (abs(x1) + abs(y1) + abs(y0))
                line.move(to: xy(q * c - extent * s, q * s + extent * c))
                line.addLine(to: xy(q * c + extent * s, q * s - extent * c))
                context.stroke(line, with: .color(.orange), lineWidth: 1.5)
            }
        }.clipped()
    }
}

struct FleetPhysics: View {
    let lang: AppLanguage
    let lab: NativeEngine
    let collection: FleetCollection
    @Binding var device: String
    let input: GSParams
    @State private var instrument = "ts"
    @State private var point: Int?
    @State private var channel = 0
    @State private var useNominal = true
    @State private var familyFilter = "All"
    @State private var rows = [StaticResult]()
    @State private var ready: StaticRequest?
    @State private var progress = 0
    @State private var failed = false
    @State private var exportFailed = false

    private var isOpen: Bool { collection == .open21 }
    private var bundleKey: String { isOpen ? "staticOpen21" : "staticT1" }
    private var t: (String, String, String, String) -> String { lang.t }
    private var local: Bool { instrument == "ts" || instrument == "cxrs" }
    private var location: Int { point ?? Int(input["point"] ?? 3) }
    private var request: StaticRequest {
        var p = input
        p["point"] = Double(location)
        p.removeValue(forKey: "ip"); p.removeValue(forKey: "fvac")
        return StaticRequest(id: instrument, catalog: collection.rawValue, nominal: isOpen && useNominal, params: p)
    }
    private var columns: [String] {
        var c = swMetrics[instrument] ?? []
        if instrument == "bolo" || instrument == "sxr" { c.append("视线数") }
        return c
    }
    private var displayedRows: [StaticResult] {
        if !isOpen || familyFilter == "All" { return rows }
        return rows.filter { $0.family == familyFilter }
    }
    private var selected: StaticResult? { rows.first { $0.id == device } ?? displayedRows.first ?? rows.first }
    private var contours: [[[Double]]] {
        let index = lab.bundle[bundleKey] as? GSData
        let id = selected?.id ?? device
        let object = index?[id] as? GSData
        return object?["contours"] as? [[[Double]]] ?? []
    }

    private static let open21Order = [
        "ITER", "JET", "WEST", "EAST", "KSTAR", "HL-3", "DIII-D",
        "AUG", "HL-2A", "TCV", "Alcator C-Mod", "COMPASS", "TCABR", "HBT-EP",
        "MAST-U", "MAST", "NSTX-U", "NSTX", "VEST", "LTX", "PEGASUS"
    ]

    @MainActor private func update(_ target: StaticRequest) async {
        guard ready != target else { return }
        ready = nil; failed = false; progress = 0; rows = []; exportFailed = false
        do {
            try await Task.sleep(nanoseconds: 75_000_000)
            guard let library = lab.bundle[bundleKey] as? GSData, !library.isEmpty else { throw GSFailure("Static library") }
            let engine = lab
            let orderedNames: [String]
            if isOpen {
                orderedNames = Self.open21Order.filter { library[$0] != nil }
            } else {
                orderedNames = library.keys.sorted()
            }
            var next = [StaticResult]()
            for name in orderedNames {
                try Task.checkCancellation()
                let item = try await Task.detached(priority: .userInitiated) {
                    try StaticResult(engine.call("fleetStatic", [
                        "id": target.id,
                        "device": name,
                        "catalog": target.catalog,
                        "nominal": target.nominal,
                        "params": target.params
                    ]))
                }.value
                try Task.checkCancellation()
                next.append(item); progress = next.count
            }
            rows = next; ready = target; channel = peak(selected)
        } catch { if !Task.isCancelled { failed = true } }
    }

    private func peak(_ row: StaticResult?) -> Int {
        let y = row?.signal["truth"] as? [Double] ?? []
        return y.indices.max { y[$0] < y[$1] } ?? 0
    }

    private func export() {
        guard ready == request, !rows.isEmpty else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.commaSeparatedText]
        panel.nameFieldStringValue = (isOpen ? "Greatsage-Open21-static-" : "Greatsage-T1-static-") + instrument + ".csv"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        var header = ["device", "family", "diagnostic", "profile_mode", "synthetic", "frame", "Ip_kA", "Bt_T", "fvac_T_m", "paxis_Pa", "residual", "axis_R_m", "axis_Z_m", "point_1based", "sample_R_m", "sample_Z_m", "bins", "warning"]
        let keys = request.params.keys.filter { $0 != "point" }.sorted()
        header += keys.map { "input_" + $0 }
        let english = AppLanguage.en
        header += columns.map { english.word($0) + " " + (swUnits[$0] ?? "") }
        func number(_ n: Double?) -> String { n.map { String($0) } ?? "" }
        var lines = [header.joined(separator: ",")]
        for row in rows {
            var cells = [row.id, row.family, instrument, request.nominal ? "nominal" : "shared", "1", "0",
                         number(row.ip), number(row.bt), number(row.field), number(row.paxis), number(row.residual)]
            cells += [number(row.axis[0]), number(row.axis[1])]
            cells += [local ? String(location + 1) : "", number(row.localR), local || instrument == "ece" ? number(row.sampleZ) : "", String(row.bins), row.warning ? "1" : "0"]
            cells += keys.map { number(request.params[$0]) }
            cells += columns.map { number(row.metrics[$0]) }
            lines.append(cells.joined(separator: ","))
        }
        do { try (lines.joined(separator: "\n") + "\n").write(to: url, atomically: true, encoding: .utf8); exportFailed = false }
        catch { exportFailed = true }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Picker("", selection: $instrument) {
                    ForEach(swIDs, id: \.self) { id in Text(lang.word(id)).tag(id) }
                }.labelsHidden().pickerStyle(.segmented)
                Button(action: export) {
                    Label(t("Export CSV", "导出 CSV", "CSV 書き出し", "CSV 내보내기"), systemImage: "square.and.arrow.up")
                }.disabled(ready != request || rows.isEmpty)
            }
            HStack(spacing: 9) {
                if isOpen {
                    Picker("", selection: $useNominal) {
                        Text(t("Device nominal", "各装置标称工况", "装置別定格", "장치별 정격")).tag(true)
                        Text(t("Shared profile", "统一基准剖面", "共通分布", "공통 분포")).tag(false)
                    }.labelsHidden().pickerStyle(.segmented).fixedSize()
                }
                if !isOpen || !useNominal {
                    let nStr = fpFormat(input["n0"])
                    let teStr = fpFormat(input["te0"])
                    let tiStr = fpFormat(input["ti0"])
                    Text(t("Shared", "共用", "共通", "공통")).fontWeight(.semibold)
                    Text("n₀ \(nStr) ×10¹⁹ m⁻³ · Tₑ₀ \(teStr) keV · Tᵢ₀ \(tiStr) keV")
                } else {
                    Text(t("Each real tokamak uses its own nominal (nₑ₀, Tₑ₀, Tᵢ₀, Bₜ, Iₚ).",
                           "每台合成托卡马克采用各自的标称运行参数 (nₑ₀, Tₑ₀, Tᵢ₀, Bₜ, Iₚ)。",
                           "各実装置が固有の定格パラメータを使用します。",
                           "각 공개 토카막의 고유 정격 운전 변수를 사용합니다."))
                }
                Spacer(minLength: 1)
                if local {
                    Text(t("Sample", "测点", "測定点", "측정점"))
                    Picker("", selection: Binding(get: { location }, set: { point = $0 })) {
                        ForEach(0..<6, id: \.self) { k in Text(String(k + 1)).tag(k) }
                    }.labelsHidden().pickerStyle(.segmented).frame(width: 176)
                }
            }.font(.system(size: 12)).foregroundStyle(gsMuted)
        }
    }

    private func attribute(_ label: String, _ value: String) -> some View {
        HStack(spacing: 4) {
            Text(label).foregroundStyle(gsMuted)
            Spacer(minLength: 1)
            Text(value).fontWeight(.semibold)
        }.lineLimit(1).minimumScaleFactor(0.72)
    }

    private func status(_ row: StaticResult) -> String {
        if instrument == "ece" {
            let n = Int(row.metrics["可反演通道"] ?? 0)
            if n == 0 { return t("All channels cut off (overdense X2). Noise only.", "全部通道处于 X2 截止区（高密度低场），无法反演温度。", "全チャネル遮断。雑音のみで温度推定はできません。", "모든 채널 차단. 잡음만 있어 온도 추정이 불가능합니다.") }
            return t("Only accessible channels contribute to temperature estimates.", "仅用可达通道反演温度。", "通過チャネルのみで温度を推定します。", "도달 채널만 온도 추정에 사용합니다.")
        }
        if instrument == "neutron" { return t("Low count or unresolved broadening. Check the exposure.", "计数少或展宽未分辨，请检查积分时间。", "低計数または線幅未分解。露光時間を確認してください。", "낮은 계수 또는 미분해 선폭. 노출 시간을 확인하세요.") }
        return t("Check signal quality and fit limits.", "请检查信号质量及拟合边界。", "信号品質と推定限界を確認してください。", "신호 품질과 추정 범위를 확인하세요.")
    }

    private func detail(_ row: StaticResult) -> some View {
        HStack(spacing: 12) {
            SignalPlot(lang: lang, id: instrument, result: row.signal, baseline: nil, channel: $channel)
                .id(row.id + instrument + (request.nominal ? "n" : "s"))
                .frame(minWidth: 330, maxWidth: .infinity).frame(height: 274).gsCard(12)
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text(row.id).font(.headline)
                    if !row.family.isEmpty {
                        Text(row.family).font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(familyColor(row.family))
                            .padding(.horizontal, 5).padding(.vertical, 2)
                            .background(familyColor(row.family).opacity(0.12), in: RoundedRectangle(cornerRadius: 4))
                    }
                    Spacer()
                    Text(t("Static GS", "静态平衡", "静的平衡", "정적 평형")).foregroundStyle(gsMuted)
                }
                Divider()
                HStack(spacing: 10) {
                    StaticCrossSection(contours: contours, row: row, channel: channel)
                        .frame(width: 122, height: 136).background(gsPaper, in: RoundedRectangle(cornerRadius: 6))
                    VStack(spacing: 6) {
                        attribute("Iₚ", fpFormat(row.ip) + " kA")
                        if let bt = row.bt {
                            attribute("Bₜ / F", fpFormat(bt, 3) + " T · " + fpFormat(row.field, 4) + " T·m")
                        } else {
                            attribute("F", fpFormat(row.field) + " T·m")
                        }
                        attribute("pₐ", fpFormat(row.paxis / 1000) + " kPa")
                        attribute(t("Axis R / Z", "磁轴 R / Z", "磁軸 R / Z", "자기축 R / Z"), fpFormat(row.axis[0], 4) + " / " + fpFormat(row.axis[1], 4) + " m")
                        attribute(t("Residual", "求解残差", "残差", "잔차"), fpFormat(row.residual, 3))
                        if local || instrument == "ece" {
                            let radii = row.signal["radius_m"] as? [Double] ?? []
                            let radius = row.localR ?? (radii.indices.contains(channel) ? radii[channel] : nil)
                            attribute("R / Z", fpFormat(radius, 4) + " / " + fpFormat(row.sampleZ, 4) + " m")
                        }
                    }
                }
                if row.warning {
                    Label(status(row), systemImage: "exclamationmark.triangle").foregroundStyle(Color(red: 0.66, green: 0.32, blue: 0.04))
                }
                Spacer(minLength: 0)
                if !isOpen {
                    Text(t("T1P_098 uses the upper axis branch, distinct from strict51.", "T1P_098 采用上磁轴分支，与 strict51 归档不同。", "T1P_098 は strict51 と異なる上側の磁軸を使用。", "T1P_098은 strict51과 다른 위쪽 자기축 분기를 사용합니다."))
                        .foregroundStyle(row.id == "T1P_098" ? gsViolet : gsMuted).fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(t("Free-boundary Lackner GS on open chamber geometry (residual < 10⁻¹⁰).",
                           "基于真实开源腔室几何的自由边界 Grad-Shafranov 平衡（残差 < 10⁻¹⁰）。",
                           "公開容器形状の自由境界 Grad-Shafranov 平衡（残差 < 10⁻¹⁰）。",
                           "공개 용기 형상의 자유경계 Grad-Shafranov 평형(잔차 < 10⁻¹⁰)."))
                        .foregroundStyle(gsMuted).fixedSize(horizontal: false, vertical: true)
                }
            }.font(.system(size: 11.5)).frame(width: 336, height: 274).gsCard(12)
        }
    }

    private func gridCell(_ s: String) -> some View {
        Text(s).lineLimit(1).minimumScaleFactor(0.7).frame(maxWidth: .infinity, alignment: .trailing)
    }

    private func line(_ row: StaticResult?) -> some View {
        HStack(spacing: 7) {
            Text(row?.id ?? t("Device", "装置", "装置", "장치")).frame(width: isOpen ? 104 : 83, alignment: .leading).lineLimit(1)
            Text(row.map { fpFormat($0.ip, 4) } ?? "Iₚ / kA").frame(width: 56, alignment: .trailing)
            if isOpen {
                Text(row.map { fpFormat($0.bt, 3) } ?? "Bₜ / T").frame(width: 48, alignment: .trailing)
            }
            Text(row.map { fpFormat($0.residual, 2) } ?? t("Residual", "残差", "残差", "잔차")).frame(width: 68, alignment: .trailing)
            if local {
                Text(row.map { fpFormat($0.localR, 4) } ?? "R / m").frame(width: 56, alignment: .trailing)
            }
            if local || instrument == "ece" {
                Text(row.map { fpFormat($0.sampleZ, 4) } ?? "Z / m").frame(width: 62, alignment: .trailing)
            }
            ForEach(columns, id: \.self) { key in
                if let row {
                    let suffix = key == "可反演通道" ? " / " + String(row.bins) : ""
                    gridCell(fpFormat(row.metrics[key]) + suffix)
                } else {
                    VStack(alignment: .trailing, spacing: 2) {
                        gridCell(lang.word(key))
                        gridCell(swUnits[key] ?? " ").foregroundStyle(gsMuted)
                    }
                }
            }
        }.padding(.horizontal, 9).padding(.vertical, 5).contentShape(Rectangle())
    }

    private var comparison: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(isOpen
                     ? t("Compare across 21 synthetic models", "21 台合成托卡马克跨装置对照", "模擬 21 装置比較", "모의 21대 장치 비교")
                     : t("Compare across devices", "跨装置对照", "装置間比較", "장치 간 비교")).font(.headline)
                Spacer()
                if isOpen {
                    Picker("", selection: $familyFilter) {
                        Text(t("All 21", "全部 21", "全 21", "전체 21")).tag("All")
                        Text(t("Large/SC", "大型/超导", "大型", "대형")).tag("Large / SC")
                        Text(t("Conv.", "常规/紧凑", "標準", "일반")).tag("Conventional")
                        Text(t("Spherical", "球形", "球状", "구형")).tag("Spherical")
                    }.labelsHidden().pickerStyle(.segmented).fixedSize()
                } else {
                    Text(t("Select a row to inspect its signal.", "选择一行查看对应装置信号。", "行を選択して信号を表示します。", "행을 선택하여 신호를 확인하세요.")).foregroundStyle(gsMuted)
                }
            }
            line(nil).font(.system(size: 11, weight: .semibold)).foregroundStyle(gsMuted)
            Divider()
            ForEach(displayedRows) { row in
                Button { device = row.id } label: {
                    line(row).foregroundStyle(row.id == selected?.id ? gsAccent : gsInk)
                        .background(row.id == selected?.id ? gsAccent.opacity(0.10) : .clear, in: RoundedRectangle(cornerRadius: 5))
                }.buttonStyle(.plain)
            }
        }.font(.system(size: 12)).gsCard(12)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                controls
                if exportFailed { Text(t("CSV export failed.", "CSV 导出失败。", "CSV の保存に失敗しました。", "CSV 저장 실패.")) }
                if ready == request {
                    if let row = selected { detail(row) }
                    comparison
                } else if failed {
                    Text(t("Static calculation failed. Check the equilibrium library and inputs.", "静态计算失败，请检查平衡库及输入。", "静的計算に失敗しました。入力と平衡ライブラリを確認してください。", "정적 계산 실패. 입력과 평형 라이브러리를 확인하세요."))
                } else {
                    VStack(spacing: 8) {
                        ProgressView(value: Double(progress), total: Double(max(1, (lab.bundle[bundleKey] as? GSData)?.count ?? 1)))
                            .frame(maxWidth: 320)
                        Text(t("Computing", "正在计算", "計算中", "계산 중") + " \(progress) / \((lab.bundle[bundleKey] as? GSData)?.count ?? 0)")
                            .font(.caption).foregroundStyle(gsMuted)
                    }.frame(maxWidth: .infinity, minHeight: 220)
                }
                Text(isOpen
                     ? t("Synthetic diagnostics across 21 synthetic models (ITER to VEST) using converged 65×129 free-boundary Grad-Shafranov equilibria. Toggle Device Nominal vs Shared Profile above to separate geometry/field effects from operating regime.",
                         "在全部 21 台参数化托卡马克（ITER 至 VEST）的 65×129 收敛自由边界 Grad-Shafranov 平衡上执行六类合成诊断前向计算。上方可一键切换「各装置标称工况」与「统一基准剖面」，对比几何/磁场效应与运行区差异。",
                         "模擬 21 装置の 65×129 自由境界 Grad-Shafranov 平衡で 6 種の合成診断を計算します。上部で装置別定格と共通分布を切り替えられます。",
                         "모의 21대 토카막의 65×129 자유경계 Grad-Shafranov 평형에서 6종 합성 진단을 계산합니다. 상단에서 장치별 정격과 공통 분포를 전환할 수 있습니다.")
                     : t("Synthetic signals from individual FreeGSNKE equilibria. Edit profiles in Diagnostics. Each machine retains its own current and field.",
                         "采用各装置独立的 FreeGSNKE 静态平衡，保留本机电流和场参数。可在合成诊断页修改共用剖面。",
                         "各装置の FreeGSNKE 静的平衡、電流と磁場を使用。合成診断で共通の分布を設定します。",
                         "장치별 FreeGSNKE 정적 평형과 고유 전류 및 자기장을 사용합니다. 합성 진단에서 공통 분포를 설정합니다."))
                    .font(.caption).foregroundStyle(gsMuted).fixedSize(horizontal: false, vertical: true)
            }.padding(12)
        }.foregroundStyle(gsInk).tint(gsAccent).monospacedDigit()
            .task(id: request) { await update(request) }
            .onAppear {
                #if GS_CAPTURE
                if let d = ProcessInfo.processInfo.environment["GS_DIAG"], swIDs.contains(d) { instrument = d }
                #endif
            }
            .onChange(of: device) { _, _ in channel = peak(selected) }
            .onChange(of: input["point"]) { _, _ in point = nil }
    }
}
