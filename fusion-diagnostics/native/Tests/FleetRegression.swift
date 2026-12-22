import Foundation

@main enum FleetRegression {
    static func main() throws {
        let root=URL(fileURLWithPath:CommandLine.arguments[1])
        let target=URL(fileURLWithPath:CommandLine.arguments[2])
        try FileManager.default.createDirectory(at:target,withIntermediateDirectories:true)
        let lib=try D6Catalog(root:root)
        let engine=try NativeEngine(root:root)
        let decoder=JSONDecoder(),encoder=JSONEncoder()
        encoder.outputFormatting=[.prettyPrinted,.sortedKeys]
        var archive:[D6Placement]=[],batch:[D6Placement]=[]
        var summary="device,layout,probes,loops,k1_lcfs_hits,k2_structures,k3_close_pairs,k4_empty_bins,k5_wall,spacing_mm,max_gap_deg,flagged_sensors,lcfs_samples\n"
        func check(_ p:D6Placement,_ machine:D6Machine,_ tag:String)throws{
            let encoded=try encoder.encode(p)
            let reopened=try decoder.decode(D6Placement.self,from:encoded)
            precondition(reopened==p && reopened.validate(machine,lib.fields))
            let a=FleetAudit(machine:machine,sensors:p.sensors)
            let counts=[a.k2,a.k3,a.k4,a.k5].map{String($0)}
            let prefix=[p.machine,tag,String(p.n),String(p.sensors.count-p.n),a.k1.map{String($0)} ?? "unknown"]
            let rest=[String(a.spacing*1000),String(a.gap),String(a.conflicts.count),String(machine.boundaries.count)]
            summary+=(prefix+counts+rest).joined(separator:",")+"\n"
        }
        var inputs=D6Ring()
        for d in lib.devices{
            for i in d.episodes.indices{
                let p=D6Placement(d,i)
                try check(p,d,"D6-ep0\(i)");archive.append(p)
                var moved=p
                moved.sensors[0].angle=(p.sensors[0].angle ?? 0)+0.25
                precondition(lib.read(d.id,p.sensors[0]) != lib.read(d.id,moved.sensors[0]))
                var bad=p;bad.sensors[0].z=100
                precondition(!bad.validate(d,lib.fields))
                do{_=try lib.csv([moved],archive:true);fatalError("archive switch")}catch{}
            }
            var raw=inputs
            raw.searchPercent=0
            let first=raw.make(d,episode:0)
            try check(first,d,"arc-v1-initial")
            let p=inputs.make(d,episode:0)
            let quality=FleetAudit(machine:d,sensors:p.sensors)
            precondition(quality.k2==0 && quality.k3==0 && quality.k4==0 && quality.k5==0 && quality.gap<=30)
            for (x,y) in zip(first.sensors,p.sensors){
                let width=d.wall.map{$0[0]}
                precondition(hypot(x.r-y.r,x.z-y.z)<=0.12*(width.max()!-width.min()!)+1e-8 && x.angle==y.angle)
            }
            precondition(p.n==78 && p.sensors.count==93 && p==inputs.make(d,episode:0))
            try check(p,d,"arc-v1-adjusted")
            try encoder.encode(p).write(to:target.appendingPathComponent(d.id+"-layout.json"))
            batch.append(p)
        }
        inputs.seed=43
        precondition(batch[0].sensors != inputs.make(lib.devices[0],episode:0).sensors)
        try Data(summary.utf8).write(to:target.appendingPathComponent("geometry-audit.csv"))
        let a=try lib.csv(archive,archive:true),b=try lib.csv(batch)
        precondition(a.split(separator:10).count==2797 && b.split(separator:10).count==931)
        try a.write(to:target.appendingPathComponent("D6-archive-30.csv"))
        try b.write(to:target.appendingPathComponent("grid-preview-10.csv"))
        print("PASS D6 2796 archived + 930 new traces / JSON replay / edits / bounds / archive separation")
        let p=try engine.call("initial",[:])
        var m="device,frame,ip_kA,fvac_Tm,axis_R_m,axis_Z_m,sample_Z_m,solver_residual,diagnostic,channels,warning,metric,value,unit\n"
        var n=0
        for id in swIDs {
            let result=try engine.call("fleetStatic",["id":id,"params":p])
            let rows=result["rows"] as! [GSData]
            precondition(rows.count==10)
            for row in rows{
                let name=row["device"] as! String
                let axis=row["axis"] as! [Double],error=row["residual"] as! Double
                precondition(error<=1e-8 && error>=0 && axis.count==2 && row["frame"] as? Int==0)
                let values=row["observed"] as! [Double]
                let count=values.count
                for key in ["truth","fit","sigma","observed"]{
                    let v=row[key] as! [Double]
                    precondition(v.count==count && !v.isEmpty && v.allSatisfy(\.isFinite))
                }
                let common=[name,"0",String(row["ip"] as! Double),String(row["fvac"] as! Double)]
                let coord=[String(axis[0]),String(axis[1]),String(row["sampleZ"] as! Double),String(error)]
                let warned=(row["warning"] as? String ?? "").isEmpty ? "0":"1"
                for metric in row["metrics"] as! [GSData] {
                    let v=(metric["value"] as? Double).map{String($0)} ?? ""
                    let tail=[id,String(count),warned,metric["label"] as! String,v,metric["unit"] as? String ?? ""]
                    m+=(common+coord+tail).joined(separator:",")+"\n"
                }
                n+=1
            }
        }
        try Data(m.utf8).write(to:target.appendingPathComponent("static-10x6.csv"))
        print("PASS",n,"T1 static combinations")
    }
}
