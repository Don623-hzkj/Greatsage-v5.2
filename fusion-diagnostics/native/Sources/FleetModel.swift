import Foundation

enum FleetCollection: String, CaseIterable, Identifiable {
    case open21
    case t1
    var id: String { rawValue }
}

struct D6Point: Codable, Equatable {
    var r, z: Double
    var angle: Double?
    var rz: [Double] { [r, z] }
    var isProbe: Bool { angle != nil }
}

struct D6Episode: Decodable {
    let seed, style, sha: String
    let sensors: [D6Point]
    let signals: [[Double]]
}

struct D6Machine: Decodable, Identifiable {
    let id, route: String
    let ip: Double
    let windings: Int
    let wall: [[Double]]
    let coils, passive, boundaries: [[[Double]]]
    let episodes: [D6Episode]
    // Optional fields populated for Open-21 real tokamaks (nil on T1 / D6 virtual devices)
    var bt: Double? = nil
    var r0: Double? = nil
    var source: String? = nil
    var wallSource: String? = nil
    var publishedProbes: Int? = nil
    var publishedLoops: Int? = nil
    var vessels: [[[Double]]]? = nil

    var isOpen: Bool { source != nil }
    var vesselPolys: [[[Double]]] { vessels ?? [] }
    var hasPublishedArray: Bool { (publishedProbes ?? 0) >= 10 }
}

struct D6Placement: Codable, Equatable {
    var format = "Greatsage.D6.v1"
    let machine: String
    let episode: Int
    let sourceHash: String
    var sensors: [D6Point]
    var recipe: String
    var generated: Bool { recipe.hasPrefix("arc-v1;") }

    init(_ d: D6Machine, _ index: Int) {
        machine = d.id; episode = index; sourceHash = d.episodes[index].sha
        sensors = d.episodes[index].sensors
        recipe = d.isOpen ? d.episodes[index].style : "D6"
    }

    var key: String { "\(machine)-\(episode)" }
    var n: Int { sensors.filter(\.isProbe).count }

    func label(_ j: Int) -> String {
        sensors[j].isProbe ? String(format: "BP-%02d", j + 1) : String(format: "FL-%02d", j - n + 1)
    }

    func validate(_ d: D6Machine, _ fields: FleetField) -> Bool {
        guard format == "Greatsage.D6.v1", machine == d.id, d.episodes.indices.contains(episode),
              sourceHash == d.episodes[episode].sha, recipe.count <= 180 else { return false }
        let loops = sensors.count - n
        if d.isOpen {
            guard !sensors.isEmpty, (0...1200).contains(n), (0...400).contains(loops) else { return false }
        } else {
            guard (1...160).contains(n), (1...60).contains(loops) else { return false }
        }
        let split = n
        return sensors.enumerated().allSatisfy { i, p in
            (i < split) == p.isProbe && abs(p.angle ?? 0) <= 1000 && fields.sample(machine, r: p.r, z: p.z, angle: p.angle) != nil
        }
    }
}

struct D6Ring {
    var probes = 78, loops = 15
    var inset = 3.0, jitter = 6.0
    var seed: UInt64 = 42
    var searchPercent = 12

    private static func idOffset(_ id: String) -> UInt64 {
        if let n = UInt64(id.suffix(3)) { return n }
        var h: UInt64 = 14695981039346656037
        for b in id.utf8 { h = (h ^ UInt64(b)) &* 1099511628211 }
        return h % 10000
    }

    // Per-device generator. Samples equal arc lengths, with a phase offset for loops.
    func make(_ d: D6Machine, episode: Int) -> D6Placement {
        var plan = D6Placement(d, episode)
        var state = seed &+ Self.idOffset(d.id) &* 12345
        func u() -> Double {
            state = state &* 6364136223846793005 &+ 1442695040888963407
            return Double(state >> 11) / 9007199254740992
        }
        let wall = d.wall
        let radius = wall.map { $0[0] }, width = (radius.max() ?? 1) - (radius.min() ?? 0)
        var lengths = [0.0], area = 0.0
        for i in wall.indices {
            let a = wall[i], b = wall[(i + 1) % wall.count]
            lengths.append(lengths.last! + hypot(b[0] - a[0], b[1] - a[1]))
            area += a[0] * b[1] - b[0] * a[1]
        }
        let sign: Double = area > 0 ? 1 : -1
        func makePoint(_ fraction: Double, _ probe: Bool) -> D6Point {
            let x = lengths.last! * fraction
            let j = (lengths.firstIndex(where: { $0 > x }) ?? wall.count) - 1
            let a = wall[j], b = wall[(j + 1) % wall.count], len = max(1e-12, lengths[j + 1] - lengths[j])
            let dr = (b[0] - a[0]) / len, dz = (b[1] - a[1]) / len
            let off = width * inset / 100
            let theta = atan2(-sign * dr, sign * dz) + (u() * 2 - 1) * jitter * Double.pi / 180
            return D6Point(
                r: a[0] + dr * (x - lengths[j]) - off * sign * dz,
                z: a[1] + dz * (x - lengths[j]) + off * sign * dr,
                angle: probe ? theta : nil
            )
        }
        plan.sensors = (0..<probes).map { makePoint((Double($0) + 0.5) / Double(probes), true) }
        plan.sensors += (0..<loops).map { makePoint((Double($0) + 0.25) / Double(loops), false) }
        plan.recipe = "arc-v1; bp=\(probes); fl=\(loops); inset_pct=\(inset); jitter_deg=\(jitter); seed=\(seed)"
        if searchPercent > 0 {
            let radius = width * Double(searchPercent) / 100
            plan.sensors = FleetAudit.clearances(d, plan.sensors, radius: radius)
            plan.recipe += "; clear=\(searchPercent)%W"
        }
        return plan
    }

    /// Compute wall-tangent poloidal angle at the nearest point on the device first wall.
    static func tangentAngle(_ d: D6Machine, r: Double, z: Double) -> Double {
        let wall = d.wall
        guard wall.count >= 3 else { return atan2(z, r) + .pi / 2 }
        var area = 0.0
        for i in wall.indices {
            let a = wall[i], b = wall[(i + 1) % wall.count]
            area += a[0] * b[1] - b[0] * a[1]
        }
        let sign: Double = area > 0 ? 1 : -1
        var bestDist = Double.infinity, bestAngle = 0.0
        for i in wall.indices {
            let a = wall[i], b = wall[(i + 1) % wall.count]
            let dr = b[0] - a[0], dz = b[1] - a[1], len2 = dr * dr + dz * dz
            guard len2 > 1e-18 else { continue }
            let t = max(0, min(1, ((r - a[0]) * dr + (z - a[1]) * dz) / len2))
            let d2 = pow(r - (a[0] + t * dr), 2) + pow(z - (a[1] + t * dz), 2)
            if d2 < bestDist {
                bestDist = d2
                let len = sqrt(len2)
                bestAngle = atan2(-sign * dr / len, sign * dz / len)
            }
        }
        return bestAngle
    }
}

final class D6Catalog: @unchecked Sendable {
    let collection: FleetCollection
    let devices: [D6Machine]
    let fields: FleetField

    convenience init(root: URL) throws {
        try self.init(root: root, collection: .t1)
    }

    init(root: URL, collection: FleetCollection) throws {
        self.collection = collection
        let jsonFile = collection == .open21 ? "Open21.json" : "D6.json"
        let binFile = collection == .open21 ? "Open21Fields.bin" : "T1Fields.bin"
        let expectedCount = collection == .open21 ? 21 : 10
        devices = try JSONDecoder().decode([D6Machine].self, from: Data(contentsOf: root.appendingPathComponent(jsonFile)))
        fields = try FleetField(root: root, file: binFile)
        guard devices.count == expectedCount, devices.allSatisfy({ d in
            !d.wall.isEmpty && d.episodes.count == 3 && d.episodes.allSatisfy {
                !$0.sensors.isEmpty && $0.signals.count == $0.sensors.count && $0.signals.allSatisfy { $0.count == 51 }
            }
        }) else { throw CocoaError(.fileReadCorruptFile) }
    }

    func find(_ id: String) -> D6Machine? { devices.first { $0.id == id } }
    func read(_ id: String, _ p: D6Point) -> [Double]? { fields.sample(id, r: p.r, z: p.z, angle: p.angle) }

    func csv(_ plans: [D6Placement], archive: Bool = false) throws -> Data {
        var out = "device,source_episode,source_npz_sha256,source_seed,operator,channel,R_m,Z_m,angle_rad,unit,recipe,point_flagged,k1_points,k2_points,k3_pairs,k4_empty,k4_gap_deg,k5_points"
        for f in 0...50 { out += ",t_\(4 * f)_ms" }
        out += "\n"
        for plan in plans {
            guard let machine = find(plan.machine), plan.validate(machine, fields) else { throw CocoaError(.fileReadCorruptFile) }
            let e = machine.episodes[plan.episode]
            let audit = FleetAudit(machine: machine, sensors: plan.sensors)
            let stats = [audit.k1.map { String($0) } ?? "unknown", String(audit.k2), String(audit.k3), String(audit.k4), String(audit.gap), String(audit.k5)]
            let recipe = "plan " + plan.recipe.replacingOccurrences(of: ",", with: " ").replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " ").replacingOccurrences(of: "\"", with: " ")
            let generated = plan.generated
            let opName: String
            if collection == .open21 {
                opName = archive ? "Open21_GS_MHD" : "Open21_GS_33x65_spline"
            } else {
                opName = archive ? "D6_archive" : "pilot_psi_33x65_spline"
            }
            for (j, p) in plan.sensors.enumerated() {
                let y: [Double]
                if archive {
                    guard plan.sensors == e.sensors else { throw CocoaError(.fileReadCorruptFile) }
                    y = e.signals[j]
                } else {
                    guard let value = read(plan.machine, p) else { throw CocoaError(.fileReadCorruptFile) }
                    y = value
                }
                let src = generated ? [plan.machine, "", "", ""] : [plan.machine, "ep0\(plan.episode)", e.sha, e.seed]
                let coords = [String(p.r), String(p.z), p.angle.map { String($0) } ?? "", p.isProbe ? "T" : "Wb/rad"]
                let meta = [recipe, audit.conflicts.contains(j) ? "1" : "0"]
                let row = src + [opName, plan.label(j)] + coords + meta + stats
                out += row.joined(separator: ",") + "," + y.map { String($0) }.joined(separator: ",") + "\n"
            }
        }
        return Data(out.utf8)
    }
}
