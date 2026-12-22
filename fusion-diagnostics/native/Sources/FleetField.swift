import Foundation
import CryptoKit

/// Per-device 2D cubic B-spline field evaluator for 51-frame ψ(R,Z) grids.
/// Supports both T1Fields.bin (GST1FL01, fixed pilot grid) and Open21Fields.bin
/// (GS21FL01, per-device adaptive grids covering all 21 synthetic models).
final class FleetField: @unchecked Sendable {
    private struct Descriptor {
        let nf, nx, ny: Int
        let r0, dr, z0, dz: Double
        let byteOffset: Int
    }
    private let rawData: Data
    private let descriptors: [String: Descriptor]
    private var cache: [String: [Double]] = [:]
    private let lock = NSLock()
    private static let t1Names = ["008","016","019","020","037","038","044","048","081","098"].map { "T1P_" + $0 }

    convenience init(root: URL) throws {
        try self.init(root: root, file: "T1Fields.bin")
    }

    init(root: URL, file: String) throws {
        let bytes = try Data(contentsOf: root.appendingPathComponent(file))
        let bad = CocoaError(.fileReadCorruptFile)
        guard bytes.count > 40,
              bytes.suffix(32).elementsEqual(SHA256.hash(data: bytes.dropLast(32))) else { throw bad }

        var map = [String: Descriptor]()
        if bytes.prefix(8).elementsEqual("GST1FL01".utf8) {
            let stride = 51 * 33 * 65 * 4
            guard bytes.count == 8 + (stride + 7) * Self.t1Names.count + 32 else { throw bad }
            for (i, id) in Self.t1Names.enumerated() {
                let pos = 8 + i * (stride + 7)
                guard bytes[pos..<(pos + 7)].elementsEqual(id.utf8) else { throw bad }
                map[id] = Descriptor(
                    nf: 51, nx: 33, ny: 65,
                    r0: 0.02, dr: 0.19919103647601794,
                    z0: -4.154635095679997, dz: 0.13106947041788436,
                    byteOffset: pos + 7
                )
            }
        } else if bytes.prefix(8).elementsEqual("GS21FL01".utf8) {
            let end = bytes.count - 32
            var p = 8
            func readU16() throws -> Int {
                guard p + 2 <= end else { throw bad }
                let v = bytes.withUnsafeBytes { Int(UInt16(littleEndian: $0.loadUnaligned(fromByteOffset: p, as: UInt16.self))) }
                p += 2; return v
            }
            func readU32() throws -> Int {
                guard p + 4 <= end else { throw bad }
                let v = bytes.withUnsafeBytes { Int(UInt32(littleEndian: $0.loadUnaligned(fromByteOffset: p, as: UInt32.self))) }
                p += 4; return v
            }
            func readF64() throws -> Double {
                guard p + 8 <= end else { throw bad }
                let bits = bytes.withUnsafeBytes { UInt64(littleEndian: $0.loadUnaligned(fromByteOffset: p, as: UInt64.self)) }
                p += 8
                let v = Double(bitPattern: bits)
                guard v.isFinite else { throw bad }
                return v
            }
            let count = try readU32()
            guard count >= 1 && count <= 512 else { throw bad }
            for _ in 0..<count {
                let idLen = try readU16()
                guard idLen > 0 && p + idLen <= end,
                      let id = String(data: bytes[p..<(p + idLen)], encoding: .utf8) else { throw bad }
                p += idLen
                let nf = try readU32(), nx = try readU32(), ny = try readU32()
                let r0 = try readF64(), dr = try readF64(), z0 = try readF64(), dz = try readF64()
                guard nf >= 1, nx >= 4, ny >= 4, dr > 0, dz > 0 else { throw bad }
                let payloadBytes = nf * nx * ny * 4
                guard p + payloadBytes <= end else { throw bad }
                map[id] = Descriptor(nf: nf, nx: nx, ny: ny, r0: r0, dr: dr, z0: z0, dz: dz, byteOffset: p)
                p += payloadBytes
            }
            guard p == end else { throw bad }
        } else {
            throw bad
        }

        rawData = bytes
        descriptors = map
        // Validate finiteness of raw floats on load (fast single pass)
        let ok = bytes.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> Bool in
            for d in map.values {
                let total = d.nf * d.nx * d.ny
                var off = d.byteOffset
                for _ in 0..<total {
                    let word = raw.loadUnaligned(fromByteOffset: off, as: UInt32.self)
                    if !Float(bitPattern: UInt32(littleEndian: word)).isFinite { return false }
                    off += 4
                }
            }
            return true
        }
        guard ok else { throw bad }
    }

    // Cardinal cubic spline coefficients incl. two ghost knots. At the second and
    // penultimate nodes, not-a-knot makes the second derivative a central difference.
    private static func prefilter(_ a: inout [Double], _ off: Int, _ step: Int, _ count: Int) {
        var u = [Double](repeating: 0, count: count + 2)
        var factor = u
        for i in 1...count { u[i] = a[off + i * step] }
        let y0 = u[1], yn = u[count]
        u[2] = (8 * u[2] - u[1] - u[3]) / 6
        u[count - 1] = (8 * u[count - 1] - u[count - 2] - u[count]) / 6
        for i in 3...(count - 2) {
            factor[i] = 1 / (4 - factor[i - 1])
            u[i] = (6 * u[i] - u[i - 1]) * factor[i]
        }
        for i in stride(from: count - 2, through: 3, by: -1) { u[i] -= u[i + 1] * factor[i] }
        u[1] = 6 * a[off + 2 * step] - 4 * u[2] - u[3]
        u[count] = 6 * a[off + (count - 1) * step] - 4 * u[count - 1] - u[count - 2]
        u[0] = 6 * y0 - 4 * u[1] - u[2]
        u[count + 1] = 6 * yn - 4 * u[count] - u[count - 1]
        for i in u.indices { a[off + i * step] = u[i] }
    }

    private func splineCoefficients(_ device: String, _ d: Descriptor) -> [Double] {
        lock.lock()
        if let existing = cache[device] {
            lock.unlock()
            return existing
        }
        lock.unlock()

        let px = d.nx + 2, py = d.ny + 2
        let frameStride = px * py
        var a = [Double](repeating: 0, count: d.nf * frameStride)
        rawData.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            var p = d.byteOffset
            for frame in 0..<d.nf {
                let off = frame * frameStride
                for ix in 1...d.nx {
                    for j in 1...d.ny {
                        let word = raw.loadUnaligned(fromByteOffset: p, as: UInt32.self)
                        a[off + ix * py + j] = Double(Float(bitPattern: UInt32(littleEndian: word)))
                        p += 4
                    }
                    Self.prefilter(&a, off + ix * py, 1, d.ny)
                }
                for j in 0..<py { Self.prefilter(&a, off + j, py, d.nx) }
            }
        }

        lock.lock()
        if let existing = cache[device] {
            lock.unlock()
            return existing
        }
        cache[device] = a
        lock.unlock()
        return a
    }

    private func weights(_ t: Double) -> ([Double], [Double]) {
        let v = 1 - t
        return (
            [v * v * v / 6, (4 - 6 * t * t + 3 * t * t * t) / 6, (1 + 3 * t + 3 * t * t - 3 * t * t * t) / 6, t * t * t / 6],
            [-v * v / 2, 1.5 * t * t - 2 * t, 0.5 + t - 1.5 * t * t, t * t / 2]
        )
    }

    func bounds(_ device: String) -> (r0: Double, r1: Double, z0: Double, z1: Double)? {
        guard let d = descriptors[device] else { return nil }
        return (d.r0, d.r0 + Double(d.nx - 1) * d.dr, d.z0, d.z0 + Double(d.ny - 1) * d.dz)
    }

    /// For angle (rad from +R to +Z), return B·n [T]. nil angle selects ψ [Wb/rad].
    /// 51 samples from 0 to 200 ms every 4 ms. Outside the grid, return nil.
    func sample(_ device: String, r: Double, z: Double, angle: Double?) -> [Double]? {
        guard let d = descriptors[device],
              r >= d.r0, r <= d.r0 + Double(d.nx - 1) * d.dr,
              z >= d.z0, z <= d.z0 + Double(d.ny - 1) * d.dz,
              (angle ?? 0).isFinite else { return nil }
        let a = splineCoefficients(device, d)
        let x = min(Double(d.nx - 1), (r - d.r0) / d.dr)
        let y = min(Double(d.ny - 1), (z - d.z0) / d.dz)
        let i = min(d.nx - 2, Int(x)), j = min(d.ny - 2, Int(y))
        let (u, du) = weights(x - Double(i)), (v, dv) = weights(y - Double(j))
        let ar = sin(angle ?? 0) / (r * d.dr), az = -cos(angle ?? 0) / (r * d.dz)
        let py = d.ny + 2, frameStride = (d.nx + 2) * py
        var samples = [Double](repeating: 0, count: d.nf)
        for k in 0..<4 {
            for h in 0..<4 {
                let w = angle == nil ? u[k] * v[h] : ar * du[k] * v[h] + az * u[k] * dv[h]
                let start = (i + k) * py + j + h
                for f in 0..<d.nf { samples[f] += a[f * frameStride + start] * w }
            }
        }
        return samples
    }

    /// Single-frame (ψ [Wb/rad], B_R [T], B_Z [T]) evaluation for interactive HUD readout.
    func sampleFrame(_ device: String, frame: Int, r: Double, z: Double) -> (psi: Double, br: Double, bz: Double)? {
        guard let d = descriptors[device], frame >= 0, frame < d.nf,
              r > 0, r >= d.r0, r <= d.r0 + Double(d.nx - 1) * d.dr,
              z >= d.z0, z <= d.z0 + Double(d.ny - 1) * d.dz else { return nil }
        let a = splineCoefficients(device, d)
        let x = min(Double(d.nx - 1), (r - d.r0) / d.dr)
        let y = min(Double(d.ny - 1), (z - d.z0) / d.dz)
        let i = min(d.nx - 2, Int(x)), j = min(d.ny - 2, Int(y))
        let (u, du) = weights(x - Double(i)), (v, dv) = weights(y - Double(j))
        let py = d.ny + 2, base = frame * (d.nx + 2) * py
        var psi = 0.0, dpsiDr = 0.0, dpsiDz = 0.0
        for k in 0..<4 {
            for h in 0..<4 {
                let c = a[base + (i + k) * py + j + h]
                psi += c * u[k] * v[h]
                dpsiDr += c * du[k] * v[h]
                dpsiDz += c * u[k] * dv[h]
            }
        }
        let br = -(dpsiDz / d.dz) / r
        let bz = (dpsiDr / d.dr) / r
        return (psi, br, bz)
    }
}
