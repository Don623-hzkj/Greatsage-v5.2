import SwiftUI
import UniformTypeIdentifiers

private let matrixAmber = Color(red: 0.65, green: 0.29, blue: 0.045)
private let famBlue = Color(red: 0.12, green: 0.35, blue: 0.78)
private let famTeal = Color(red: 0.05, green: 0.48, blue: 0.44)
private let famAmber = Color(red: 0.76, green: 0.38, blue: 0.04)

func familyColor(_ family: String) -> Color {
    switch family {
    case "Large / SC": return famBlue
    case "Conventional": return famTeal
    case "Spherical": return famAmber
    default: return gsAccent
    }
}

func familyTitle(_ family: String, _ lang: AppLanguage) -> String {
    switch family {
    case "Large / SC": return lang.t("Large / Superconducting", "大型 / 超导", "大型・超伝導", "대형 / 초전도")
    case "Conventional": return lang.t("Medium / Conventional", "常规 / 紧凑", "中小型・標準", "중소형 / 일반")
    case "Spherical": return lang.t("Spherical / Low-A", "球形 / 低环径比", "球状トカマク", "구형 토카막")
    default: return family
    }
}

func episodeShortLabel(_ style: String, _ index: Int, _ lang: AppLanguage) -> String {
    if style.hasPrefix("Open") { return lang.t("Open", "开源", "公開", "공개") }
    if style.contains("ref_ring") { return lang.t("Ref", "参考环", "標準", "표준") }
    if style.contains("dense") { return lang.t("Dense", "密集", "高密", "고밀") }
    if style.contains("sparse") { return lang.t("Sparse", "精简", "簡略", "간략") }
    return "EP0\(index)  \(style.prefix(2))"
}

private struct MatrixResult {
    let index, probes, loops: Int
    let style, rawStyle, csv: String
    let k1: Int?
    let k2, k3, k4, k5, issues: Int
    let mm, gap: Double
    init(_ d: D6Machine, _ i: Int) {
        let e = d.episodes[i], a = FleetAudit(machine: d, sensors: d.episodes[i].sensors)
        index = i; probes = e.sensors.filter(\.isProbe).count; loops = e.sensors.count - probes
        rawStyle = e.style
        style = e.style.hasPrefix("Open") ? "Open" : String(e.style.prefix(2))
        k1 = a.k1; k2 = a.k2; k3 = a.k3; k4 = a.k4; k5 = a.k5
        issues = [a.k1 ?? 0, a.k2, a.k3, (a.gap > 30 ? 1 : a.k4), a.k5].filter { $0 > 0 }.count
        mm = a.spacing * 1000; gap = a.gap
        let first = [d.id, d.route, String(d.ip), String(d.windings), "ep0\(i)", e.style, e.seed, e.sha]
        let nums = [String(probes), String(loops), String(d.boundaries.count), a.k1.map { String($0) } ?? "", String(a.k2), String(a.k3), String(a.k4), String(a.k5)]
        let last = [String(mm), String(gap), String(issues), a.k1 == nil ? "4" : "5"]
        csv = (first + nums + last).joined(separator: ",")
    }
}

private struct MatrixRow: Identifiable {
    let index: Int
    let id, route, family: String
    let ip: Double
    let bt, r0: Double?
    let source, wallSource: String?
    let pubBP, pubFL: Int
    let isOpen: Bool
    let wall, vessels, coils, lcfs: Path
    let probes, loops: [CGPoint]
    let results: [MatrixResult]

    init(_ idx: Int, _ d: D6Machine, thumbW: Double, thumbH: Double) {
        index = idx
        id = d.id
        family = d.route
        ip = d.ip
        bt = d.bt
        r0 = d.r0
        source = d.source
        wallSource = d.wallSource
        pubBP = d.publishedProbes ?? 0
        pubFL = d.publishedLoops ?? 0
        isOpen = d.isOpen
        route = d.isOpen
            ? String(format: "R₀ %.2f m · %.0f kA · %.2f T", d.r0 ?? 0, d.ip, d.bt ?? 0)
            : (d.route + "  ·  " + String(Int(d.ip)) + " kA")
        results = d.episodes.indices.map { MatrixResult(d, $0) }
        let s0 = d.episodes[0].sensors
        let all = d.wall + d.vesselPolys.flatMap { $0 } + d.coils.flatMap { $0 } + s0.map(\.rz)
        let rr = all.map { $0[0] }.filter(\.isFinite), zz = all.map { $0[1] }.filter(\.isFinite)
        let left = rr.min() ?? 0, right = rr.max() ?? 1, bottom = zz.min() ?? -1, top = zz.max() ?? 1
        let scale = min((thumbW - 10) / max(0.01, right - left), (thumbH - 10) / max(0.01, top - bottom))
        let cx = thumbW * 0.5, cy = thumbH * 0.5
        func pt(_ r: Double, _ z: Double) -> CGPoint {
            CGPoint(x: cx + (r - (left + right) / 2) * scale, y: cy - (z - (bottom + top) / 2) * scale)
        }
        func trace(_ groups: [[[Double]]]) -> Path {
            var path = Path()
            for poly in groups where !poly.isEmpty {
                for (n, point) in poly.enumerated() {
                    let p = pt(point[0], point[1])
                    if n == 0 { path.move(to: p) } else { path.addLine(to: p) }
                }
                path.closeSubpath()
            }
            return path
        }
        wall = trace([d.wall])
        vessels = trace(d.vesselPolys)
        coils = trace(d.coils)
        lcfs = trace(d.boundaries.first.map { [$0] } ?? [])
        probes = s0.filter(\.isProbe).map { pt($0.r, $0.z) }
        loops = s0.filter { !$0.isProbe }.map { pt($0.r, $0.z) }
    }
}

private struct MatrixData {
    let rows: [MatrixRow]
    let s1, openCount, flagged, partial, count: Int
    let csv: Data
    init(_ catalog: D6Catalog) {
        let isOpen = catalog.collection == .open21
        rows = catalog.devices.enumerated().map { MatrixRow($0.offset + 1, $0.element, thumbW: isOpen ? 86 : 60, thumbH: isOpen ? 98 : 74) }
        let all = rows.flatMap { $0.results }
        count = all.count
        s1 = all.filter { $0.style == "S1" }.count
        openCount = all.filter { $0.style == "Open" }.count
        flagged = all.filter { $0.issues > 0 }.count
        partial = all.filter { $0.k1 == nil }.count
        let header = "device,route,Ip_kA,windings,episode,style,seed,source_sha256,probes,flux_loops,n_lcfs_samples,k1_lcfs_points,k2_structure_intersections,k3_same_type_pairs_under_20mm,k4_empty_bins_of_24,k5_out_of_bounds,min_same_type_spacing_mm,max_poloidal_gap_deg,flagged_rules,assessed_rules"
        csv = Data((([header] + all.map { $0.csv }).joined(separator: "\r\n") + "\r\n").utf8)
    }
}

@MainActor private enum MatrixCache {
    static var cache = [ObjectIdentifier: Task<MatrixData, Never>]()
    static func audit(_ catalog: D6Catalog) async -> MatrixData {
        let key = ObjectIdentifier(catalog)
        if let saved = cache[key] { return await saved.value }
        let work = Task.detached(priority: .userInitiated) { MatrixData(catalog) }
        cache[key] = work
        return await work.value
    }
}

private struct TrueScaleOverlay: View {
    let lang: AppLanguage
    let catalog: D6Catalog
    let open: (String, Int) -> Void
    @State private var highlight: String?

    private let picks: [(String, Color)] = [
        ("ITER", Color(red: 0.28, green: 0.56, blue: 1.0)),
        ("JET", Color(red: 0.14, green: 0.78, blue: 0.96)),
        ("WEST", Color(red: 0.16, green: 0.86, blue: 0.74)),
        ("EAST", Color(red: 0.98, green: 0.76, blue: 0.22)),
        ("KSTAR", Color(red: 0.58, green: 0.88, blue: 0.30)),
        ("DIII-D", Color(red: 0.22, green: 0.85, blue: 0.52)),
        ("TCV", Color(red: 1.0, green: 0.54, blue: 0.22)),
        ("MAST-U", Color(red: 1.0, green: 0.34, blue: 0.42)),
        ("Alcator C-Mod", Color(red: 0.76, green: 0.50, blue: 1.0)),
        ("VEST", Color(red: 0.98, green: 0.40, blue: 0.72)),
    ]

    var body: some View {
        HStack(spacing: 14) {
            Canvas { ctx, size in
                let rMin = -0.25, rMax = 8.95, zMin = -4.95, zMax = 4.95
                let u = min((size.width - 34) / (rMax - rMin), (size.height - 24) / (zMax - zMin))
                let ox = 24.0 - rMin * u
                let oy = size.height * 0.5
                func xy(_ r: Double, _ z: Double) -> CGPoint { CGPoint(x: ox + r * u, y: oy - z * u) }
                // Grid
                for rv in stride(from: 0.0, through: 8.0, by: 2.0) {
                    let x = xy(rv, 0).x
                    var l = Path(); l.move(to: CGPoint(x: x, y: 4)); l.addLine(to: CGPoint(x: x, y: size.height - 14))
                    ctx.stroke(l, with: .color(.white.opacity(rv == 0 ? 0.35 : 0.10)), lineWidth: rv == 0 ? 1.1 : 0.5)
                    ctx.draw(Text("\(Int(rv))m").font(.system(size: 8.5, design: .monospaced)).foregroundColor(.white.opacity(0.55)), at: CGPoint(x: x, y: size.height - 7))
                }
                for zv in [-4.0, -2.0, 0.0, 2.0, 4.0] {
                    let y = xy(0, zv).y
                    var l = Path(); l.move(to: CGPoint(x: 20, y: y)); l.addLine(to: CGPoint(x: size.width - 6, y: y))
                    ctx.stroke(l, with: .color(.white.opacity(zv == 0 ? 0.25 : 0.08)), lineWidth: 0.5)
                }
                for (name, color) in picks {
                    guard let d = catalog.find(name), !d.wall.isEmpty else { continue }
                    let focused = highlight == nil || highlight == name
                    var p = Path()
                    p.addLines(d.wall.map { xy($0[0], $0[1]) })
                    p.closeSubpath()
                    if highlight == name {
                        ctx.fill(p, with: .color(color.opacity(0.22)))
                    }
                    ctx.stroke(p, with: .color(color.opacity(focused ? 0.95 : 0.22)), lineWidth: highlight == name ? 2.4 : 1.45)
                }
            }
            .frame(width: 245, height: 158)
            .background(fleetDark, in: RoundedRectangle(cornerRadius: 7))

            VStack(alignment: .leading, spacing: 7) {
                Text(lang.t("True-to-Scale Poloidal Overlay (15.5× Span: VEST 0.40 m → ITER 6.20 m)",
                            "真实等比例截面叠加（15.5 倍尺度跨度：VEST 0.40 m → ITER 6.20 m）",
                            "実寸スケール比較（15.5 倍：VEST 0.40 m → ITER 6.20 m）",
                            "실제 축척 단면 비교 (15.5배: VEST 0.40 m → ITER 6.20 m)"))
                    .font(.system(size: 13, weight: .bold))
                Text(lang.t("Hover a device to highlight its physical chamber on the shared metric R–Z grid; click to open its simulation bench.",
                            "悬停高亮对应装置在同一物理米制坐标系中的真空室轮廓；单击直接进入该装置的仿真与布设工作台。",
                            "ホバーで実寸輪郭を強調、クリックで配置・シミュレーション画面へ移動します。",
                            "마우스를 올려 실제 축척 윤곽을 강조하고 클릭하여 시뮬레이션 화면으로 이동합니다."))
                    .font(.caption).foregroundStyle(gsMuted)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 126), spacing: 6)], alignment: .leading, spacing: 6) {
                    ForEach(picks, id: \.0) { name, color in
                        let r0 = catalog.find(name)?.r0 ?? 0
                        let shortName = name == "Alcator C-Mod" ? "C-Mod" : name
                        Button { open(name, 0) } label: {
                            HStack(spacing: 5) {
                                Circle().fill(color).frame(width: 7, height: 7)
                                Text(shortName).fontWeight(.semibold).lineLimit(1)
                                Spacer(minLength: 2)
                                Text(String(format: "%.2fm", r0)).foregroundStyle(gsMuted)
                            }
                            .font(.system(size: 11))
                            .padding(.horizontal, 7).padding(.vertical, 4)
                            .background(highlight == name ? color.opacity(0.14) : gsPaper, in: RoundedRectangle(cornerRadius: 5))
                            .overlay(RoundedRectangle(cornerRadius: 5).stroke(highlight == name ? color : gsRule, lineWidth: 0.8))
                        }
                        .buttonStyle(.plain)
                        .onHover { over in highlight = over ? name : (highlight == name ? nil : highlight) }
                    }
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }.gsCard(12)
    }
}

struct FleetOverview: View {
    let lang: AppLanguage
    let catalog: D6Catalog
    let open: (String, Int) -> Void
    @State private var data: MatrixData?
    @State private var hovered: String?
    @State private var failed = false
    @State private var familyFilter = "All"
    @State private var showScaleOverlay = true

    private var t: (String, String, String, String) -> String { lang.t }
    private var isOpen: Bool { catalog.collection == .open21 }

    private func save(_ dataset: MatrixData) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = isOpen ? "Greatsage-Open21-audit.csv" : "Greatsage-D6-audit.csv"
        panel.allowedContentTypes = [.commaSeparatedText]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do { try dataset.csv.write(to: url, options: .atomic) } catch { failed = true }
    }

    // MARK: - Open-21 Interactive Atlas UI
    private func openCard(_ row: MatrixRow) -> some View {
        let accent = familyColor(row.family)
        let cardHovered = hovered == row.id
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 10) {
                Button { open(row.id, 0) } label: {
                    Canvas { c, _ in
                        c.fill(row.coils, with: .color(Color(red: 0.58, green: 0.54, blue: 0.98).opacity(0.75)))
                        c.stroke(row.vessels, with: .color(fleetCyan.opacity(0.65)), lineWidth: 0.75)
                        c.fill(row.lcfs, with: .color(fleetMint.opacity(0.22)))
                        c.stroke(row.lcfs, with: .color(fleetMint.opacity(0.85)), lineWidth: 0.9)
                        c.stroke(row.wall, with: .color(.white.opacity(0.92)), lineWidth: 1.15)
                        let pStep = max(1, row.probes.count / 90)
                        for (i, pt) in row.probes.enumerated() where i % pStep == 0 {
                            c.fill(Path(ellipseIn: CGRect(x: pt.x - 1.2, y: pt.y - 1.2, width: 2.4, height: 2.4)), with: .color(fleetOrange))
                        }
                        let lStep = max(1, row.loops.count / 60)
                        for (i, pt) in row.loops.enumerated() where i % lStep == 0 {
                            c.fill(Path(CGRect(x: pt.x - 1.3, y: pt.y - 1.3, width: 2.6, height: 2.6)), with: .color(fleetYellow))
                        }
                    }
                    .frame(width: 86, height: 98)
                    .background(fleetDark, in: RoundedRectangle(cornerRadius: 6))
                }.buttonStyle(.plain)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 5) {
                        Text(String(format: "%02d", row.index))
                            .font(.system(size: 10, weight: .bold, design: .monospaced))
                            .foregroundStyle(accent)
                            .padding(.horizontal, 4).padding(.vertical, 1)
                            .background(accent.opacity(0.12), in: RoundedRectangle(cornerRadius: 3))
                        Text(row.id).font(.system(size: 14.5, weight: .bold)).lineLimit(1)
                        Spacer(minLength: 0)
                    }
                    Text(row.route).font(.system(size: 11, weight: .medium)).foregroundStyle(gsInk).lineLimit(1).minimumScaleFactor(0.82)
                    Text(row.source ?? "").font(.system(size: 10.5)).foregroundStyle(gsMuted).lineLimit(1)
                    HStack(spacing: 5) {
                        if row.pubBP > 0 || row.pubFL > 0 {
                            Text(t("Open", "开源", "公開", "공개") + " BP \(row.pubBP) · FL \(row.pubFL)")
                                .font(.system(size: 10.5, weight: .semibold)).foregroundStyle(gsViolet)
                                .padding(.horizontal, 5).padding(.vertical, 2)
                                .background(gsViolet.opacity(0.10), in: RoundedRectangle(cornerRadius: 4))
                        } else {
                            Text(t("Ref Ring ready", "已建参考环", "標準配置済", "표준 링 준비"))
                                .font(.system(size: 10.5, weight: .semibold)).foregroundStyle(gsAccent)
                                .padding(.horizontal, 5).padding(.vertical, 2)
                                .background(gsAccent.opacity(0.10), in: RoundedRectangle(cornerRadius: 4))
                        }
                    }.padding(.top, 2)
                    if let ws = row.wallSource {
                        Text(t("Wall:", "壁面:", "壁:", "벽:") + " " + ws)
                            .font(.system(size: 10)).foregroundStyle(gsMuted).lineLimit(1)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }

            HStack(spacing: 6) {
                ForEach(row.results, id: \.index) { r in
                    let isPub = r.style == "Open"
                    let col = isPub ? gsViolet : gsAccent
                    Button { open(row.id, r.index) } label: {
                        HStack(spacing: 3) {
                            Text(episodeShortLabel(r.rawStyle, r.index, lang)).fontWeight(.semibold)
                            Spacer(minLength: 0)
                            Text("\(r.probes)+\(r.loops)").foregroundStyle(gsMuted)
                        }
                        .font(.system(size: 10.5)).lineLimit(1).minimumScaleFactor(0.75)
                        .padding(.horizontal, 7).padding(.vertical, 5)
                        .frame(maxWidth: .infinity)
                        .background(col.opacity(0.08), in: RoundedRectangle(cornerRadius: 5))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(col.opacity(0.32), lineWidth: 0.8))
                    }.buttonStyle(.plain)
                }
            }
        }
        .padding(11)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(cardHovered ? accent : gsRule, lineWidth: cardHovered ? 1.4 : 0.8))
        .onHover { over in hovered = over ? row.id : (hovered == row.id ? nil : hovered) }
    }

    private func openAtlas(_ d: MatrixData) -> some View {
        let families = ["Large / SC", "Conventional", "Spherical"]
        let shownFamilies = familyFilter == "All" ? families : [familyFilter]
        return VStack(alignment: .leading, spacing: 11) {
            HStack(spacing: 10) {
                Text(t("21 Synthetic Tokamaks", "合成 21 台托卡马克装置图谱", "模擬 21 装置トカマク図譜", "모의 21대 토카막 장치 도감"))
                    .font(.title2.bold())
                Spacer()
                Picker("", selection: $familyFilter) {
                    Text(t("All 21", "全部 21", "全 21", "전체 21")).tag("All")
                    Text(t("Large/SC (7)", "大型/超导 (7)", "大型 (7)", "대형 (7)")).tag("Large / SC")
                    Text(t("Conv. (7)", "常规/紧凑 (7)", "標準 (7)", "일반 (7)")).tag("Conventional")
                    Text(t("Spherical (7)", "球形 (7)", "球状 (7)", "구형 (7)")).tag("Spherical")
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Toggle(t("True scale", "等比例叠加", "実寸比較", "실제 축척"), isOn: $showScaleOverlay)
                    .toggleStyle(.button).controlSize(.regular)
                Button { save(d) } label: {
                    Label(t("Export audit · CSV", "导出核查 · CSV", "検査出力 · CSV", "검사 내보내기 · CSV"), systemImage: "square.and.arrow.up")
                }
            }

            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if showScaleOverlay {
                        TrueScaleOverlay(lang: lang, catalog: catalog, open: open)
                    }
                    ForEach(shownFamilies, id: \.self) { fam in
                        let items = d.rows.filter { $0.family == fam }
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(spacing: 8) {
                                RoundedRectangle(cornerRadius: 2).fill(familyColor(fam)).frame(width: 4, height: 15)
                                Text(familyTitle(fam, lang) + "  (\(items.count))")
                                    .font(.system(size: 13.5, weight: .bold)).foregroundStyle(familyColor(fam))
                                Spacer()
                            }.padding(.top, 2)
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 278, maximum: 390), spacing: 11)], spacing: 11) {
                                ForEach(items) { row in openCard(row) }
                            }
                        }
                    }
                }.padding(1)
            }
        }
    }

    // MARK: - T1 / D6 30-Layout Matrix (preserved intact)
    private func thumbnail(_ row: MatrixRow) -> some View {
        HStack(spacing: 10) {
            Canvas { c, _ in
                c.stroke(row.wall, with: .color(.white), lineWidth: 1.15)
                c.fill(row.coils, with: .color(.orange))
                c.stroke(row.coils, with: .color(.orange), lineWidth: 0.8)
            }.frame(width: 60, height: 74).background(gsInk, in: RoundedRectangle(cornerRadius: 6))
            VStack(alignment: .leading, spacing: 6) {
                Text(row.id).font(.system(size: 14, weight: .bold))
                Text(row.route).font(.system(size: 11)).foregroundStyle(gsMuted)
            }
        }.frame(width: 184, alignment: .leading)
    }

    private func cell(_ r: MatrixResult, _ id: String) -> some View {
        let key = id + String(r.index)
        let color = r.style == "S1" ? gsViolet : gsAccent
        let issueColor = r.issues > 0 ? matrixAmber : (r.k1 == nil ? gsMuted : gsAccent)
        return Button { open(id, r.index) } label: {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    Text(r.style).bold().foregroundStyle(color).padding(.horizontal, 5).padding(.vertical, 2)
                        .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 4))
                    Text("BP \(r.probes)  FL \(r.loops)").fontWeight(.semibold)
                    Spacer(minLength: 0)
                    Image(systemName: r.issues > 0 ? "exclamationmark.triangle" : (r.k1 == nil ? "questionmark.circle" : "checkmark.circle")).foregroundStyle(issueColor)
                    Text("\(r.issues)/\(r.k1 == nil ? 4 : 5)").foregroundStyle(issueColor).bold()
                }
                HStack {
                    Text("K3  \(r.k3)").foregroundStyle(r.k3 > 0 ? matrixAmber : gsMuted)
                    Spacer()
                    Text(gsNumber(r.mm, 1) + " mm").bold()
                }
                HStack {
                    Text("K4  \(r.k4)/24").foregroundStyle(r.k4 > 0 || r.gap > 30 ? matrixAmber : gsMuted)
                    Spacer()
                    Text("Δθ  " + gsNumber(r.gap, 1) + "°")
                }
            }.font(.system(size: 11.5)).lineLimit(1).minimumScaleFactor(0.78)
                .padding(.horizontal, 10).padding(.vertical, 8).frame(maxWidth: .infinity)
                .background(hovered == key ? color.opacity(0.09) : Color.white, in: RoundedRectangle(cornerRadius: 7))
                .overlay(RoundedRectangle(cornerRadius: 7).stroke(hovered == key ? color : gsRule))
                .contentShape(Rectangle())
        }.buttonStyle(.plain)
            .onHover { v in if v { hovered = key } else if hovered == key { hovered = nil } }
            .help(id + "  ep0\(r.index)    K1  " + (r.k1.map { String($0) } ?? "—") + "    K2  \(r.k2)    K3  \(r.k3)    K4  \(r.k4)    K5  \(r.k5)")
    }

    private var header: some View {
        HStack(spacing: 10) {
            Text(t("Device", "装置", "装置", "장치")).frame(width: 184, alignment: .leading)
            ForEach(0..<3, id: \.self) { i in
                Text("D6    /    ep0\(i)").frame(maxWidth: .infinity, alignment: .leading).padding(.leading, 9)
            }
        }.font(.system(size: 12, weight: .semibold)).foregroundStyle(gsMuted).padding(.vertical, 7).background(gsPaper)
    }

    private func legend(_ d: MatrixData) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 16) {
                Text("S1  " + t("MAST-derived", "MAST 迁移", "MAST 由来", "MAST 기반") + "  ·  \(d.s1)").foregroundStyle(gsViolet)
                Text("S2  " + t("Uniform ring", "均匀环", "均等配置", "균일 링") + "  ·  \(d.count - d.s1)").foregroundStyle(gsAccent)
                Text(t("Flagged layouts", "待复核布局", "要確認の配置", "검토 필요") + "  \(d.flagged)/\(d.count)").foregroundStyle(matrixAmber)
                Text(t("K1 unavailable", "K1 无边界样本", "K1 標本なし", "K1 표본 없음") + "  \(d.partial)").foregroundStyle(gsMuted)
            }.font(.callout.bold())
            Text(t("K3 · Same-type pairs below 20 mm and minimum spacing. K4 · Empty sectors and largest angular gap.",
                   "K3 为同类间距小于 20 mm 的点对数及最小间距。K4 为 24 个极向分区中的空区数，Δθ 为最大角间隔。",
                   "K3 は同種間隔 20 mm 未満の組数と最小間隔。K4 は 24 区画の空き数、Δθ は最大角度間隔。",
                   "K3은 같은 유형의 20 mm 미만 쌍 수와 최소 간격입니다. K4는 24개 중 빈 구간 수, Δθ는 최대 각도 간격입니다."))
            Text(t("Badge · Flagged rules / assessed rules. K1 is omitted without LCFS samples. Select a layout to inspect.",
                   "右上角显示有问题的规则数 / 已检查规则数。缺少 LCFS 样本时跳过 K1。点击任意布局查看详情。",
                   "右上は要確認項目数 / 検査項目数。LCFS 標本がなければ K1 は除外。配置を選んで詳細を表示。",
                   "오른쪽 위는 경고 규칙 수 / 검사 규칙 수입니다. LCFS 표본이 없으면 K1을 제외합니다. 배치를 선택해 상세 정보를 봅니다."))
        }.font(.system(size: 12)).foregroundStyle(gsMuted).frame(maxWidth: .infinity, alignment: .leading).gsCard(12)
    }

    private func t1Matrix(_ d: MatrixData) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Text(t("D6 layout comparison", "D6 跨装置布局对比", "D6 装置別配置比較", "D6 장치별 배치 비교")).font(.title2.bold())
                Spacer()
                Button { save(d) } label: {
                    Label(t("Export all checks", "导出全部检查", "全検査を出力", "전체 검사 내보내기") + " · CSV", systemImage: "square.and.arrow.up")
                }
            }
            legend(d)
            header
            ScrollView {
                LazyVStack(spacing: 9) {
                    ForEach(d.rows) { row in
                        HStack(spacing: 10) {
                            thumbnail(row)
                            ForEach(row.results, id: \.index) { item in cell(item, row.id) }
                        }
                    }
                }.padding(1)
            }
        }
    }

    var body: some View {
        Group {
            if let data {
                if isOpen { openAtlas(data) } else { t1Matrix(data) }
            } else {
                ProgressView(t("Checking layouts…", "正在检查布局…", "配置を検査中…", "배치 검사 중…"))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .foregroundStyle(gsInk).monospacedDigit().padding(17).background(gsPaper)
        .task(id: ObjectIdentifier(catalog)) {
            data = nil
            let result = await MatrixCache.audit(catalog)
            if !Task.isCancelled { data = result }
        }
        .alert(t("Export failed", "导出失败", "書き出し失敗", "내보내기 실패"), isPresented: $failed) { Button("OK", role: .cancel) {} }
    }
}
