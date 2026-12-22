import Foundation
private struct Query:Decodable{
    let r,z:Double
    let angle:Double?
    let expected:[Double]
    let archive:[Double]?
}
@main struct FieldCheck{
    static func main() throws{
        let a=CommandLine.arguments
        let model=try FleetField(root:URL(fileURLWithPath:a[1]))
        let all=try JSONDecoder().decode([String:[Query]].self,from:Data(contentsOf:URL(fileURLWithPath:a[2])))
        precondition(all.count==10)
        precondition(model.sample("unknown",r:2,z:0,angle:nil)==nil)
        for (r,z) in [(Double.nan,0.0),(0.01999,1),(6.395,1),(2,-4.155),(2,4.234)]{
            precondition(model.sample("T1P_008",r:r,z:z,angle:nil)==nil)
        }
        precondition(model.sample("T1P_008",r:2,z:1,angle:.infinity)==nil)
        var worst=0.0, count=0
        for device in all.keys.sorted(){
            var obs=[0.0,0.0],err=obs
            for q in all[device]!{
                guard let p=model.sample(device,r:q.r,z:q.z,angle:q.angle) else{fatalError(device)}
                precondition(p.count==51 && q.expected.count==51)
                for i in p.indices{
                    let delta=abs(p[i]-q.expected[i])
                    precondition(delta.isFinite)
                    worst=max(worst,delta)
                    if let y=q.archive {
                        let j=q.angle==nil ? 1:0
                        obs[j]+=y[i]*y[i]
                        err[j]+=(p[i]-y[i])*(p[i]-y[i])
                        count+=1
                    }
                }
            }
            print(String(format:"| %@ | %.3f%% | %.3f%% |",device,100*sqrt(err[0]/obs[0]),100*sqrt(err[1]/obs[1])))
        }
        print(count,"D6 values, max difference to SciPy",worst)
        precondition(worst<1e-9)
    }
}
