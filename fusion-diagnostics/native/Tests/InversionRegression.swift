import Foundation

@main enum InversionRegression {
    static func main() throws {
        let root = URL(fileURLWithPath: CommandLine.arguments[1])
        let engine = try NativeEngine(root: root)
        let openCat = try D6Catalog(root: root, collection: .open21)
        let t1Cat = try D6Catalog(root: root, collection: .t1)

        // 1. 6-Diagnostic Joint Bayesian Inversion across all 21 Open-21 synthetic models (+ nuisance calib!)
        var maxJointZ = 0.0
        var minBits = Double.infinity
        for d in openCat.devices {
            let res = try engine.call("invertAll", [
                "catalog": "open21", "device": d.id, "calibrate": true, "noiseScale": 1.0, "seed": 42
            ])
            let bits = (res["infoGainBits"] as? Double) ?? 0
            precondition(bits > 30, "Low info gain \(bits) on \(d.id)")
            minBits = min(minBits, bits)
            let params = res["parameters"] as! [[String: Any]]
            precondition(params.count == 9, "Expected 9 posterior parameters (7 physics + 2 nuisance) on \(d.id)")
            for p in params {
                let mean = p["mean"] as! Double, sd = p["sd"] as! Double, z = abs(p["zError"] as! Double)
                precondition(mean.isFinite && sd > 0 && sd.isFinite && z < 3.5, "Bad posterior on \(d.id): \(p["key"] ?? "") z=\(z)")
                maxJointZ = max(maxJointZ, z)
            }
            let corr = res["corr"] as! [[Double]]
            precondition(corr.count == 9 && corr[0].count == 9)
        }
        print("PASS invertAll (21 Open-21 models, 6 diags + 2 nuisance): min infoGain = \(String(format: "%.1f", minBits)) bits, max |z| = \(String(format: "%.2f", maxJointZ))")

        // Also test 6-diag joint inversion on T1P_037 & T1P_081
        for id in ["T1P_037", "T1P_081"] {
            let res = try engine.call("invertAll", ["catalog": "t1", "device": id, "calibrate": false, "seed": 7])
            precondition((res["infoGainBits"] as! Double) > 25)
        }
        print("PASS invertAll (T1 virtual devices T1P_037 & T1P_081)")

        // 2. Magnetic GP Field Inversion on representative Open-21 + T1P_081
        for (cat, name) in [(openCat, "ITER"), (openCat, "EAST"), (openCat, "DIII-D"), (openCat, "MAST-U"), (t1Cat, "T1P_037"), (t1Cat, "T1P_081")] {
            let m = cat.find(name)!
            let wR = m.wall.map { $0[0] }, wZ = m.wall.map { $0[1] }
            let r0 = wR.min()!, r1 = wR.max()!, z0 = wZ.min()!, z1 = wZ.max()!
            let gridR = (0..<17).map { r0 + (r1 - r0) * Double($0) / 16.0 }
            let gridZ = (0..<21).map { z0 + (z1 - z0) * Double($0) / 20.0 }
            let sensors: [[String: Any]] = m.episodes[0].sensors.enumerated().map { i, s in
                var row: [String: Any] = ["r": s.r, "z": s.z, "value": m.episodes[0].signals[i][25], "name": "S\(i)"]
                row["angle"] = s.angle as Any
                return row
            }
            let targets: [[String: Any]] = m.episodes[1].sensors.enumerated().map { i, s in
                var row: [String: Any] = ["r": s.r, "z": s.z, "value": m.episodes[1].signals[i][25], "name": "T\(i)"]
                row["angle"] = s.angle as Any
                return row
            }
            let res = try engine.call("invertMagGP", [
                "device": name, "rSpan": r1 - r0, "sensors": sensors,
                "usedMask": Array(repeating: true, count: sensors.count),
                "gridR": gridR, "gridZ": gridZ, "evalTargets": targets
            ])
            let psiMap = res["psiMap"] as! [Double]
            let sdMap = res["sdMap"] as! [Double]
            precondition(psiMap.count == 17 * 21 && psiMap.allSatisfy(\.isFinite))
            precondition(sdMap.allSatisfy { $0 >= 0 && $0.isFinite })
        }
        print("PASS invertMagGP (ITER, EAST, DIII-D, MAST-U, T1P_037, T1P_081)")

        // 3. Green-Function Current Density Tomography across representative devices
        for (catName, cat, name) in [("open21", openCat, "ITER"), ("open21", openCat, "EAST"), ("open21", openCat, "DIII-D"), ("open21", openCat, "MAST-U"), ("open21", openCat, "VEST"), ("t1", t1Cat, "T1P_037")] {
            let m = cat.find(name)!
            let sensors: [[String: Any]] = m.episodes[0].sensors.enumerated().map { i, s in
                var row: [String: Any] = ["r": s.r, "z": s.z, "name": "C\(i)"]
                row["angle"] = s.angle as Any
                return row
            }
            let res = try engine.call("invertTomo", [
                "catalog": catName, "device": name, "sensors": sensors,
                "usedMask": Array(repeating: true, count: sensors.count)
            ])
            let ipTrue = res["ipTrue_kA"] as! Double
            let ipMean = res["ipMean_kA"] as! Double
            let relErr = abs(ipMean - ipTrue) / ipTrue
            precondition(relErr < 0.05, "Tomography Ip error too high on \(name): \(relErr)")
        }
        print("PASS invertTomo (all devices Ip recovery within 5%)")

        // 4. Bayesian D-Optimal Sensor Placement monotonicity check
        let iter = openCat.find("ITER")!
        let ring = D6Ring(probes: 24, loops: 8, inset: 3.0, jitter: 0.0, seed: 42, searchPercent: 12).make(iter, episode: 0)
        let cands: [[String: Any]] = ring.sensors.map { s in
            var row: [String: Any] = ["r": s.r, "z": s.z]
            row["angle"] = s.angle as Any
            return row
        }
        let opt = try engine.call("invertOptimal", [
            "device": "ITER", "wall": iter.wall, "existing": [], "candidates": cands, "kAdd": 8, "rSpan": 4.3
        ])
        let recs = opt["recommendations"] as! [[String: Any]]
        precondition(recs.count == 8 && (opt["totalBits"] as! Double) > 10)
        var prevGain = Double.infinity
        for r in recs {
            let g = r["gainBits"] as! Double
            precondition(g > 0 && g <= prevGain + 1e-6, "Non-diminishing greedy gain!")
            prevGain = g
        }
        print("PASS invertOptimal (D-optimal greedy 8 sites, diminishing marginal bits verified)")
    }
}
