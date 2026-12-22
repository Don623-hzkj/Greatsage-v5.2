import Foundation

@main enum Open21Regression {
    static func main() throws {
        let root = URL(fileURLWithPath: CommandLine.arguments[1])
        let lib = try D6Catalog(root: root, collection: .open21)
        let engine = try NativeEngine(root: root)
        let decoder = JSONDecoder(), encoder = JSONEncoder()
        precondition(lib.devices.count == 21, "Expected 21 open-source tokamaks")

        var totalTraces = 0
        var maxSplineDiff = 0.0
        for d in lib.devices {
            precondition(d.isOpen && d.episodes.count == 3 && !d.boundaries.isEmpty, "Bad Open-21 machine \(d.id)")
            for i in d.episodes.indices {
                let p = D6Placement(d, i)
                let encoded = try encoder.encode(p)
                let reopened = try decoder.decode(D6Placement.self, from: encoded)
                precondition(reopened == p && reopened.validate(d, lib.fields), "Validation failed for \(d.id) ep0\(i)")

                // Verify Swift B-spline matches Python RectBivariateSpline archive signals
                let e = d.episodes[i]
                for (j, s) in e.sensors.enumerated() {
                    guard let live = lib.read(d.id, s) else { fatalError("Nil sample for \(d.id) ch \(j)") }
                    precondition(live.count == 51 && live.allSatisfy(\.isFinite))
                    for f in 0..<51 {
                        let diff = abs(live[f] - e.signals[j][f])
                        if diff > maxSplineDiff { maxSplineDiff = diff }
                    }
                    totalTraces += 1
                }
                let a = FleetAudit(machine: d, sensors: p.sensors)
                precondition(a.k1 != nil, "Missing LCFS for \(d.id)")
            }

            // Test sensor rotation sensitivity & single-frame HUD field query
            var moved = D6Placement(d, 0)
            if let idx = moved.sensors.firstIndex(where: \.isProbe) {
                moved.sensors[idx].angle = (moved.sensors[idx].angle ?? 0) + 0.35
                precondition(lib.read(d.id, d.episodes[0].sensors[idx]) != lib.read(d.id, moved.sensors[idx]), "Probe rotation invariant on \(d.id)")
            }
            let s0 = d.episodes[0].sensors[0]
            let frameSample = lib.fields.sampleFrame(d.id, frame: 25, r: s0.r, z: s0.z)
            precondition(frameSample != nil && frameSample!.psi.isFinite && frameSample!.br.isFinite && frameSample!.bz.isFinite)

            // Test arc-length ring generator on all 21 real chambers
            let ring = D6Ring(probes: 36, loops: 12, inset: 3.0, jitter: 4.0, seed: 42, searchPercent: 12)
            let gen = ring.make(d, episode: 0)
            precondition(gen.n == 36 && gen.sensors.count == 48 && gen.validate(d, lib.fields))
        }
        precondition(maxSplineDiff < 1e-4, "Spline mismatch \(maxSplineDiff)")
        let batchPlans = lib.devices.map { D6Ring(probes: 24, loops: 8, inset: 3.0, jitter: 3.0, seed: 7, searchPercent: 12).make($0, episode: 0) }
        let csv = try lib.csv(batchPlans)
        precondition(csv.split(separator: 10).count == 21 * 32 + 1)
        print("PASS Open-21 geometry & MHD fields: 21 devices, 63 layouts, \(totalTraces) traces, max spline diff = \(String(format: "%.3e", maxSplineDiff))")

        // Verify all 21 devices x 6 diagnostics x 2 modes (shared + nominal) inside native JavaScriptCore!
        let initParams = try engine.call("initial", [:])
        var evalCount = 0
        for nominal in [false, true] {
            for id in swIDs {
                let res = try engine.call("fleetStatic", ["id": id, "catalog": "open21", "nominal": nominal, "params": initParams])
                let rows = res["rows"] as! [GSData]
                precondition(rows.count == 21, "Expected 21 rows for \(id)")
                for row in rows {
                    let residual = row["residual"] as! Double
                    precondition(residual >= 0 && residual <= 1e-8)
                    for key in ["x", "truth", "observed", "sigma", "fit"] {
                        let arr = row[key] as! [Double]
                        precondition(!arr.isEmpty && arr.allSatisfy(\.isFinite))
                    }
                    evalCount += 1
                }
            }
        }
        print("PASS Open-21 native JSC six diagnostics: \(evalCount) combinations (21 x 6 x 2 modes)")
    }
}
