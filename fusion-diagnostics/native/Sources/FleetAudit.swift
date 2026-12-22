import Foundation

// Geometry screen in metres. The LCFS set is a sample, not an episode-wide envelope.
struct FleetAudit {
    let conflicts: Set<Int>   // Point indices for K1, K2, both ends of K3 pairs and K5.
    let k1: Int?              // nil means no usable LCFS sample.
    let k2: Int
    let k3: Int               // Count pairs, not unique points.
    let k4: Int               // Empty bins, independent of the circular gap.
    let k5: Int
    let gap: Double           // Largest adjacent polar-angle difference in degrees.
    let spacing: Double       // Minimum like-kind spacing, or infinity when no pairs exist.

    init(machine: D6Machine, sensors: [D6Point]) {
        let wall = AuditPolygon(machine.wall)
        let surfaces = machine.boundaries.compactMap(AuditPolygon.init)
        var structures = machine.coils.compactMap(AuditPolygon.init)
        structures.append(contentsOf: machine.passive.compactMap(AuditPolygon.init))
        // Match the source generator's polar origin and bin orientation.
        let center = wall?.mean ?? AuditPoint(0,0)
        let positions = sensors.map { AuditPoint($0.r,$0.z) }
        var alerts = Set<Int>(), counts = [Int](repeating: 0, count: 24)
        var plasma = 0, overlaps = 0, pairs = 0, outside = 0
        var minSquared = Double.infinity
        var angles = [Double]()
        angles.reserveCapacity(sensors.count)
        for (i,s) in sensors.enumerated() {
            let p = positions[i]
            if surfaces.contains(where: { $0.containsOrTouches(p, clearance: 0.02) }) {
                plasma += 1
                alerts.insert(i)
            }
            if structures.contains(where: { $0.containsOrTouches(p) }) {
                overlaps += 1
                alerts.insert(i)
            }
            for j in 0..<i where (sensors[j].angle == nil) == (s.angle == nil) {
                let dr = p.r - positions[j].r, dz = p.z - positions[j].z
                let d2 = dr*dr + dz*dz
                minSquared = min(minSquared, d2)
                if d2 < auditMinSquared {
                    pairs += 1
                    alerts.insert(i)
                    alerts.insert(j)
                }
            }
            let theta = atan2(p.z-center.z, p.r-center.r)
            angles.append(theta)
            let bin = min(23,max(0,Int((theta + .pi) * (12 / Double.pi))))
            counts[bin] += 1

            if wall?.encloses(p, angle:s.angle) != true {
                outside += 1
                alerts.insert(i)
            }
        }
        angles.sort()
        var largest = 2 * Double.pi
        if let first = angles.first, let last = angles.last {
            largest += first - last
            for j in 1..<angles.count {
                largest = max(largest,angles[j]-angles[j-1])
            }
        }
        conflicts = alerts
        k1 = surfaces.isEmpty ? nil : plasma
        k2 = overlaps
        k3 = pairs
        k4 = counts.filter { $0 == 0 }.count
        k5 = outside
        spacing = minSquared.squareRoot()
        gap = largest * 180 / .pi
    }
}

private let auditEpsilon = 1e-12
private let auditMinSquared = (0.02-auditEpsilon)*(0.02-auditEpsilon)

private struct AuditPoint {
    let r,z: Double
    init(_ r: Double, _ z: Double) { self.r = r; self.z = z }
}

private struct AuditPolygon {
    let points: [AuditPoint]
    let r0,r1,z0,z1: Double
    let mean: AuditPoint

    init?(_ raw: [[Double]]) {
        guard raw.count >= 3 else {return nil}
        var loR=Double.infinity, hiR = -Double.infinity
        var loZ=Double.infinity, hiZ = -Double.infinity
        var sumR=0.0, sumZ=0.0, area=0.0
        var a=[AuditPoint]()
        a.reserveCapacity(raw.count)
        for vertex in raw {
            guard vertex.count >= 2, vertex[0].isFinite, vertex[1].isFinite else {return nil}
            let r=vertex[0],z=vertex[1]
            sumR += r; sumZ += z
            loR=min(loR,r); hiR=max(hiR,r)
            loZ=min(loZ,z); hiZ=max(hiZ,z)
            if let prev=a.last {area += prev.r*z-r*prev.z}
            a.append(AuditPoint(r,z))
        }
        area += a[a.count-1].r*a[0].z-a[0].r*a[a.count-1].z
        guard abs(area)>auditEpsilon else {return nil}
        points=a
        r0=loR; r1=hiR; z0=loZ; z1=hiZ
        mean=AuditPoint(sumR/Double(a.count),sumZ/Double(a.count))
    }

    // Ray casting and exact point-to-segment distance, including the closing edge.
    // Positive clearance is open at 20 mm. For structural contact, count the edge.
    func containsOrTouches(_ p:AuditPoint, clearance:Double=0, strict:Bool=false)->Bool {
        let margin=max(clearance,auditEpsilon)
        if p.r<r0-margin || p.r>r1+margin || p.z<z0-margin || p.z>z1+margin {return false}
        var a=points[points.count-1], interior=false
        let d=max(clearance-auditEpsilon,auditEpsilon)
        for b in points {
            let dr=b.r-a.r,dz=b.z-a.z
            if (a.z>p.z) != (b.z>p.z), a.r+(p.z-a.z)*dr/dz>p.r {interior.toggle()}
            if p.z>=min(a.z,b.z)-margin, p.z<=max(a.z,b.z)+margin,
               p.r>=min(a.r,b.r)-margin, p.r<=max(a.r,b.r)+margin {
                let u=p.r-a.r,v=p.z-a.z,len=dr*dr+dz*dz
                let t=len>0 ? max(0,min(1,(u*dr+v*dz)/len)):0
                let x=u-t*dr,y=v-t*dz
                if x*x+y*y < d*d {return !strict}
            }
            a=b
        }
        return interior
    }

    // Footprint convention follows D6 check_probe_segments: ±5 mm along angle.
    // A concave wall can cut the interior even with both endpoints inside.
    func encloses(_ p: AuditPoint, angle:Double?) -> Bool {
        guard let angle else {return containsOrTouches(p,strict:true)}
        let dr=cos(angle)*0.005,dz=sin(angle)*0.005
        let a=AuditPoint(p.r-dr,p.z-dz),b=AuditPoint(p.r+dr,p.z+dz)
        guard containsOrTouches(a,strict:true), containsOrTouches(b,strict:true) else {return false}
        let left=min(a.r,b.r)-auditEpsilon,right=max(a.r,b.r)+auditEpsilon
        let bottom=min(a.z,b.z)-auditEpsilon,top=max(a.z,b.z)+auditEpsilon
        var v=points[points.count-1]
        for w in points {
            if max(v.r,w.r)>=left,min(v.r,w.r)<=right,max(v.z,w.z)>=bottom,min(v.z,w.z)<=top,
               straddles(a,b,v,w),straddles(v,w,a,b) {return false}
            v=w
        }
        return true
    }

    private func straddles(_ a:AuditPoint,_ b:AuditPoint,_ v:AuditPoint,_ w:AuditPoint)->Bool {
        let x=b.r-a.r,y=b.z-a.z
        let p=x*(v.z-a.z)-y*(v.r-a.r),q=x*(w.z-a.z)-y*(w.r-a.r)
        let tol=auditEpsilon*(abs(x)+abs(y))
        return min(p,q)<=tol && max(p,q) >= -tol
    }
}

// Deterministic local search. No modification to the source archive. Keep
// angular coverage and the requested probe direction, and never invent LCFS.
extension FleetAudit {
    static func clearances(_ machine:D6Machine,_ input:[D6Point],radius:Double)->[D6Point] {
        guard let wall=AuditPolygon(machine.wall) else{return input}
        let surfaces=machine.boundaries.compactMap(AuditPolygon.init)
        let solids=(machine.coils+machine.passive).compactMap(AuditPolygon.init)
        var out=input
        let original=FleetAudit(machine:machine,sensors:input)
        func zone(_ p:D6Point)->Int{
            Int((atan2(p.z-wall.mean.z,p.r-wall.mean.r)+Double.pi)*12/Double.pi).clamped(0,23)
        }
        var bins=[Int](repeating:0,count:24)
        for s in input{bins[zone(s)]+=1}
        let stepSize = machine.isOpen ? max(0.005, radius / 32.0) : 0.005
        let limit=max(1,Int((radius/stepSize).rounded(.down)))
        let steps=(0..<24).map{j in (cos(Double(j)*Double.pi/12),sin(Double(j)*Double.pi/12))}
        for i in original.conflicts.sorted(){
            let s=out[i]
            let initial=zone(s)
            // 2 = structural, spacing or wall problem. 1 = LCFS proximity only.
            func cost(_ q:D6Point)->Int{
                let p=AuditPoint(q.r,q.z)
                if bins[initial]<=1 && zone(q) != initial{return 2}
                for j in out.indices where j != i && out[j].isProbe==q.isProbe {
                    let dr=q.r-out[j].r,dz=q.z-out[j].z
                    if dr*dr+dz*dz<auditMinSquared{return 2}
                }
                if !wall.encloses(p,angle:q.angle) || solids.contains(where:{$0.containsOrTouches(p)}){return 2}
                return surfaces.contains(where:{$0.containsOrTouches(p,clearance:0.02)}) ? 1:0
            }
            var best=cost(s)
            if best==0{continue}
            var next=s
            search:for distance in 1...limit{
                let a=Double(distance)*stepSize
                for (dr,dz) in steps{
                    let q=D6Point(r:s.r+a*dr,z:s.z+a*dz,angle:s.angle)
                    let score=cost(q)
                    if score<best{next=q;best=score}
                    if best==0{break search}
                }
            }
            out[i]=next;bins[initial]-=1;bins[zone(next)]+=1
        }
        let final=FleetAudit(machine:machine,sensors:out)
        guard final.gap<=max(30,original.gap)+1e-8 && final.k4<=original.k4 else{return input}
        return out
    }
}
private extension Int{
    func clamped(_ a:Int,_ b:Int)->Int { Swift.max(a,Swift.min(b,self)) }
}
