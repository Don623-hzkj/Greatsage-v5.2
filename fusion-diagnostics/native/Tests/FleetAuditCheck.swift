// swiftc -O -swift-version 5 -target arm64-apple-macosx14.0 -parse-as-library Sources/{FleetField,FleetModel,FleetAudit}.swift Tests/FleetAuditCheck.swift -o /tmp/gs-audit
// /tmp/gs-audit Resources/D6.json
import Foundation

@main enum FleetAuditCheck {
    static func simulation(_ sensors: [D6Point], wall:[[Double]]=[[0,0],[2,0],[2,2],[0,2]],
                           lcfs:[[[Double]]]=[], coils:[[[Double]]]=[], passive:[[[Double]]]=[]) -> FleetAudit {
        let d=D6Machine(id:"unit",route:"test",ip:0,windings:0,wall:wall,coils:coils,passive:passive,boundaries:lcfs,episodes:[])
        return FleetAudit(machine:d,sensors:sensors)
    }
    static func loop(_ x:Double,_ y:Double)->D6Point {D6Point(r:x,z:y,angle:nil)}
    static func probe(_ x:Double,_ y:Double)->D6Point {D6Point(r:x,z:y,angle:0)}

    static func main() throws {
        let empty=simulation([])
        precondition(empty.gap==360 && empty.k4==24 && empty.k1==nil && empty.spacing.isInfinite)
        let mixed=simulation([probe(1,1),loop(1,1),loop(1.02,1),probe(1.019,1)])
        precondition(mixed.k3==1 && mixed.conflicts==[0,3] && abs(mixed.spacing-0.019)<1e-12)
        let pair=simulation([loop(1.8,1),loop(1,1.8)])
        precondition(pair.k4==22 && abs(pair.gap-270)<1e-10)
        let box=[[0.5,0.5],[1.5,0.5],[1.5,1.5],[0.5,1.5],[0.5,0.5]]
        let sample=[loop(1,1),loop(1.52,1),probe(1.519,1),probe(0.5,0.5)]
        let plasma=simulation(sample,lcfs:[box,box])
        precondition(plasma.k1==3 && plasma.conflicts==[0,2,3])
        let collision=simulation(sample,coils:[box],passive:[box])
        precondition(collision.k2==2 && collision.conflicts==[0,3])
        let wall=[[0.0,0],[2,0],[2,2],[1.0003,2],[1.0003,0.5],[1.0001,0.5],[1.0001,2],[0,2]]
        let crossing=simulation([probe(1,1),loop(1,1),loop(0,1),probe(0.005,1)],wall:wall)
        precondition(crossing.k5==3 && crossing.conflicts==[0,2,3])
        let path=CommandLine.arguments.dropFirst().first ?? "Resources/D6.json"
        let machines=try JSONDecoder().decode([D6Machine].self,from:Data(contentsOf:URL(fileURLWithPath:path)))
        let start=Date()
        // Counts independently checked using Shapely polygon distance/intersects/
        // contains_properly and NumPy pairwise distances + circular differences.
        // Indices: K1 (-1 means missing), K2, K3 pairs, K4 bins, K5, conflict count.
        let expected:[String:[[Int]]]=[
            "008":[[38,0,2,0,0,42],[30,0,2,0,0,32],[26,0,1,0,0,28]],
            "016":[[77,0,1,0,0,79],[80,0,1,0,0,82],[41,0,0,0,0,41]],
            "019":[[-1,0,1,0,0,2],[-1,0,2,0,0,4],[-1,0,1,0,0,2]],
            "020":[[9,0,1,0,0,11],[27,0,0,0,0,27],[13,0,2,0,0,17]],
            "037":[[12,0,1,0,0,14],[9,0,1,0,0,11],[12,0,0,0,0,12]],
            "038":[[22,0,1,0,0,24],[37,0,1,0,0,39],[32,0,1,0,0,34]],
            "044":[[47,0,1,0,0,49],[46,0,3,0,0,52],[39,0,0,0,0,39]],
            "048":[[-1,0,0,0,0,0],[-1,0,0,0,0,0],[-1,0,0,0,0,0]],
            "081":[[4,1,2,0,0,9],[3,1,19,2,4,41],[3,2,20,2,3,42]],
            "098":[[12,0,0,0,0,12],[11,1,0,0,0,12],[10,0,1,0,1,13]]
        ]
        var rows=[FleetAudit]()
        for m in machines {
            for (i,e) in m.episodes.enumerated() {
                let audit=FleetAudit(machine:m,sensors:e.sensors)
                rows.append(audit)
                let result=[audit.k1 ?? -1,audit.k2,audit.k3,audit.k4,audit.k5,audit.conflicts.count]
                print(m.id,i,result,String(format:"%.3f mm, %.3f°",audit.spacing*1000,audit.gap))
                precondition(result==expected[String(m.id.suffix(3))]?[i],"D6 count mismatch \(result) for \(m.id) ep\(i)")
                precondition((audit.gap>30)==(m.id=="T1P_081" && i>0))
            }
        }
        precondition(rows.count==30 && rows.filter{$0.k3>0}.count==21)
        print("PASS 30 geometries and synthetic boundary cases. Audit time (ms)",-start.timeIntervalSinceNow*1000)
    }
}
