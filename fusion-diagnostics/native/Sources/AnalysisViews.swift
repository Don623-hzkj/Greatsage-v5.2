import SwiftUI
import AppKit
import Charts
import UniformTypeIdentifiers

private typealias Record = [String: Any]
private let navy = Color(red:0.09,green:0.19,blue:0.29)
private let ocean = Color(red:0.01,green:0.47,blue:0.45)
private let copper = Color(red:0.72,green:0.32,blue:0.09)
private let faint = Color(red:0.86,green:0.89,blue:0.92)
private func number(_ v: Any?) -> Double { (v as? NSNumber)?.doubleValue ?? .nan }
private func fmtA(_ v:Any?, _ digits:Int = 4) -> String {
    let x = number(v)
    return x.isFinite ? String(format:"%.*g",digits,x) : "—"
}
private func errA(_ text:String) -> NSError { NSError(domain:"Greatsage", code:1, userInfo:[NSLocalizedDescriptionKey:text]) }
private func storeA(_ name:String,_ lang:AppLanguage,_ bytes:() throws ->Data) {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "Greatsage-" + name
    panel.allowedContentTypes = [name.hasSuffix(".csv") ? .commaSeparatedText : .json]
    guard panel.runModal() == .OK, let url = panel.url else { return }
    do { try bytes().write(to:url,options:.atomic) }
    catch {
        let alert = NSAlert()
        alert.messageText = lang.t("Could not save file","无法保存文件","ファイルを保存できません","파일 저장 실패")
        alert.informativeText = url.lastPathComponent
        alert.runModal()
    }
}
private struct AnalysisCard<Content:View>:View {
    @ViewBuilder let content:Content
    var body:some View {
        VStack(alignment:.leading,spacing:12){content}
            .frame(maxWidth:.infinity,alignment:.leading).padding(15)
            .background(.white,in:RoundedRectangle(cornerRadius:10))
            .overlay(RoundedRectangle(cornerRadius:10).stroke(faint))
    }
}
private struct AnalysisPage<Content:View>:View {
    @ViewBuilder let content:Content
    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14){content}.padding(18)
        }.foregroundStyle(navy).tint(ocean).monospacedDigit()
            .background(Color(red:0.945,green:0.957,blue:0.973))
    }
}
private struct StatA: View {
    var label:String
    var value:String
    init(_ label:String,_ value:String){self.label=label;self.value=value}
    var body:some View {
        VStack(alignment:.leading,spacing:5){
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.system(size:17,weight:.semibold)).lineLimit(1).minimumScaleFactor(0.65)
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}
private final class SolverA:ObservableObject {
    @Published var data:Record = [:]
    @Published var failed=false
    @Published var busy=false
    private var generation=0
    private var job:Task<Void,Never>?
    @MainActor func run(_ engine:NativeEngine,_ op:String,_ args:Record) {
        generation += 1
        let id=generation
        job?.cancel()
        busy=true;failed=false
        job=Task { [weak self] in
            try? await Task.sleep(nanoseconds:70_000_000)
            guard !Task.isCancelled else {return}
            let output=await Task.detached(priority:.userInitiated) { try? engine.call(op,args) }.value
            guard let self, self.generation==id, !Task.isCancelled else {return}
            self.failed=output?.isEmpty != false
            self.data=output ?? [:]
            self.busy=false
        }
    }
}
private struct BusyA:View {
    let failed:Bool,lang:AppLanguage
    var body:some View{
        if failed {
            Text(lang.t("Calculation failed. Check units and uncertainties, or reset.","计算失败，请核对单位和误差或恢复示例。","計算失敗。単位と誤差を確認するか、初期化してください。","계산 실패. 단위와 오차를 확인하거나 초기화하세요.")).foregroundStyle(copper)
        } else { ProgressView().controlSize(.small).frame(maxWidth:.infinity) }
    }
}
private struct CrossA:View {
    let wall:[[Double]],probes:[[Double]],loops:[[Double]]
    var focus:[Double]?=nil
    var contours:[[[Double]]]=[]
    var chords:[Double]=[]
    var points:[Double]=[]
    var body:some View {
        Canvas { ctx,size in
            let all=(wall+probes+loops).filter{$0.count>=2}
            guard !all.isEmpty else{return}
            let r=all.map{$0[0]},z=all.map{$0[1]}
            let r0=r.min()!,r1=r.max()!,z0=z.min()!,z1=z.max()!
            let scale=min((size.width-20)/max(0.001,r1-r0),(size.height-20)/max(0.001,z1-z0))
            func pt(_ p:[Double])->CGPoint {
                CGPoint(x:size.width/2+(p[0]-(r0+r1)/2)*scale,y:size.height/2-(p[1]-(z0+z1)/2)*scale)
            }
            for (i,path) in ([wall]+contours).enumerated() where path.count>2 {
                var line=Path()
                line.addLines(path.map(pt));line.closeSubpath()
                ctx.fill(line,with:.color(i==0 ? faint.opacity(0.35) : ocean.opacity(0.08)))
                ctx.stroke(line,with:.color(i==0 ? navy.opacity(0.55):ocean.opacity(0.7)),lineWidth:1)
            }
            for x in chords {
                var line=Path();line.addLines([pt([x,z0]),pt([x,z1])])
                ctx.stroke(line,with:.color(.blue),style:StrokeStyle(lineWidth:1,dash:[3,4]))
            }
            let groups: [[[Double]]] = [probes,loops,points.map{[$0,0.0]},focus.map{[$0]} ?? []]
            for (i,group) in groups.enumerated() {
                for p in group {
                    let a=pt(p),w:CGFloat=i==3 ? 11 : 6
                    let rect=CGRect(x:a.x-w/2,y:a.y-w/2,width:w,height:w)
                    let path=i==1 ? Path(rect) : Path(ellipseIn:rect)
                    ctx.fill(path,with:.color([.purple,navy,ocean,copper][i]))
                    ctx.stroke(path,with:.color(.white),lineWidth:0.8)
                }
            }
        }
    }
}
private let settingsA:[String:Double]=["ip":607.5,"n0":4.2,"power":1.25,"gain":1.08,"offset":0.32,"noise":1,"seed":42]
private let maskA=(0..<22).map{![5,9,15,21].contains($0)}
private struct JointState:Equatable {
    var p=settingsA
    var mask=maskA
    var calibrate=true
    var rows:[[String:Double]]?
    var linked:[String:Double]?
    var file=""
}
struct JointView:View {
    let lang:AppLanguage
    let lab:NativeEngine
    let linked:[String:Double]?
    @State private var state=JointState()
    @State private var fileError=false
    @StateObject private var solver=SolverA()
    private var lib:Record { lab.bundle["lib"] as? Record ?? [:] }
    private var fit:Record { solver.data["fit"] as? Record ?? [:] }
    private var rows:[Record] { solver.data["input"] as? [Record] ?? [] }
    private var t:(String,String,String,String)->String {lang.t}
    private func compute(){
        var args:Record=["settings":state.p,"used":state.mask,"calibrate":state.calibrate]
        args["rows"]=state.rows
        args["linked"]=state.linked
        solver.run(lab,"joint",args)
    }
    private func load(){
        let panel=NSOpenPanel();panel.allowedContentTypes=[.commaSeparatedText,.plainText]
        guard panel.runModal() == .OK,let url=panel.url else{return}
        do {
            let err=errA("CSV")
            guard (try url.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? Int.max)<=50000 else {throw err}
            var text=try String(contentsOf:url,encoding:.utf8)
            if text.first=="\u{feff}"{text.removeFirst()}
            let lines=text.split(whereSeparator:{$0.isNewline})
            guard lines.count==23,lines[0]=="channel,unit,value,sigma,used",rows.count==22 else {throw err}
            var data=[String:(String,Double,Double,Bool)]()
            for line in lines.dropFirst(){
                let a=line.split(separator:",",omittingEmptySubsequences:false).map{$0.trimmingCharacters(in:.whitespaces)}
                guard a.count==5,data[a[0]]==nil,["0","1"].contains(a[4]),
                      let value=Double(a[2]),let sigma=Double(a[3]),
                      a[2].rangeOfCharacter(from:CharacterSet(charactersIn:"xXpP"))==nil,
                      a[3].rangeOfCharacter(from:CharacterSet(charactersIn:"xXpP"))==nil,
                      abs(value)<=1e5,(1e-8...1e5).contains(sigma) else{throw err}
                data[a[0]]=(a[1],value,sigma,a[4]=="1")
            }
            var next=JointState();next.rows=[];next.mask=[];next.file=url.lastPathComponent
            next.calibrate=state.calibrate
            for row in rows {
                guard let a=data[row["name"] as? String ?? ""],a.0==row["unit"] as? String else {throw err}
                next.rows?.append(["value":a.1,"sigma":a.2]);next.mask.append(a.3)
            }
            state=next;fileError=false
        } catch {fileError=true}
    }
    private func csv(){
        let lines=rows.map{r in
            let name=r["name"] as? String ?? "",unit=r["unit"] as? String ?? ""
            return [name,unit,String(number(r["value"])),String(number(r["sigma"])),(r["used"] as? Bool)==true ? "1":"0"].joined(separator:",")
        }
        storeA("observations.csv",lang){Data((["channel,unit,value,sigma,used"]+lines+[""]).joined(separator:"\n").utf8)}
    }
    var body:some View{
        AnalysisPage {
            HStack{
                Text(t("Joint inference","联合反演","統合推定","통합 추론")).font(.title2.bold())
                Spacer()
                Button(t("Reset","恢复示例","初期化","초기화")){state=JointState();fileError=false}
                if let linked { Button(t("Use TS","载入 TS","TS 連携","TS 연결")){state=JointState(linked:linked)} }
                Button(t("Import CSV","导入 CSV","CSV 読込","CSV 가져오기"),action:load).disabled(rows.isEmpty || solver.busy)
                Button(t("Export CSV","导出 CSV","CSV 保存","CSV 저장"),action:csv).disabled(rows.isEmpty || solver.busy)
                Button(t("Save JSON","保存 JSON","JSON 保存","JSON 저장")){
                    storeA("posterior.json",lang){try JSONSerialization.data(withJSONObject:solver.data,options:[.prettyPrinted,.sortedKeys])}
                }.buttonStyle(.borderedProminent).disabled(fit.isEmpty || solver.busy)
            }
            if fileError {Text(t("Use the exported 22-channel template with matching names, units and positive σ.","请使用 22 通道模板，保留名称、单位并填写正标准差。","22 チャンネルのテンプレートと同じ名称・単位、正の σ が必要です。","22채널 양식의 이름과 단위를 유지하고 양수 σ를 입력하세요.")).foregroundStyle(copper)}
            HStack(alignment:.top,spacing:14){
                AnalysisCard {controls}.frame(width:224)
                VStack(alignment:.leading,spacing:12){
                    if fit.isEmpty {BusyA(failed:solver.failed,lang:lang)}
                    else {
                        VStack(spacing:12){posterior}
                            .opacity(solver.busy ? 0.25:1)
                            .overlay {if solver.busy {ProgressView().controlSize(.small)}}
                    }
                }.frame(maxWidth:.infinity)
            }
            if !rows.isEmpty {channels.opacity(solver.busy ? 0.4:1).disabled(solver.busy)}
        }
        .onChange(of:linked,initial:true){_,v in
            if let v, state.linked != v {state=JointState(linked:v)}
            else {compute()}
        }
        .onChange(of:state){_,_ in compute()}
    }
    private func slider(_ title:String,_ key:String,_ range:ClosedRange<Double>,_ step:Double)->some View{
        VStack(spacing:2){
            HStack{Text(title);Spacer();Text(fmtA(state.p[key],5)).foregroundStyle(ocean).bold()}
            Slider(value:Binding(get:{state.p[key] ?? range.lowerBound},set:{state.p[key]=$0}),in:range,step:step).controlSize(.small).accessibilityLabel(title)
        }
    }
    @ViewBuilder private var controls:some View{
        if state.rows==nil && state.linked==nil {
            Text(t("Synthetic inputs","合成观测","合成観測","합성 관측")).font(.headline)
            slider("Iₚ  /  kA","ip",570...630,0.5)
            slider("n₀  /  10¹⁹ m⁻³","n0",2...6,0.05)
            slider("α","power",0.65...1.85,0.025)
            slider(t("Gain","增益","ゲイン","이득"),"gain",0.7...1.3,0.01)
            slider("INT-2  /  10¹⁹ m⁻²","offset",-0.8...0.8,0.01)
            slider(t("Noise ×","噪声倍数","ノイズ倍率","잡음 배수"),"noise",0.75...3,0.05)
            Button {state.p["seed"]=Double(UInt32(state.p["seed"] ?? 42) &+ 0x9e3779b9)} label:{
                Label(t("Seed","随机种子","シード","시드")+" · "+String(Int(state.p["seed"] ?? 42)),systemImage:"arrow.clockwise")
            }.controlSize(.small)
        }else{Text(state.linked != nil ? t("TS density + magnetic + interferometer","TS 密度、磁诊断与干涉弦","TS 密度・磁気・干渉計","TS 밀도 · 자기 · 간섭계") : state.file).font(.headline)}
        Divider()
        let labels=[t("Magnetic probes","磁探针","磁気プローブ","자기 탐침"),t("Flux loops","磁通环","磁束ループ","자속 루프"),t("Interferometry","干涉仪","干渉計","간섭계"),t("Local density","局域密度","局所密度","국소 밀도")]
        ForEach(0..<4,id:\.self){j in
            let range=[0..<6,6..<10,10..<16,16..<22][j]
            Toggle(labels[j],isOn:Binding(get:{range.contains{state.mask[$0]}},set:{v in for k in range {state.mask[k]=v && maskA[k]}}))
        }
        Toggle(t("Estimate gain & offset","联合估计增益与零偏","ゲイン・オフセット推定","이득 및 오프셋 추정"),isOn:$state.calibrate)
        Text("\(state.mask.filter{$0}.count) / 22 · "+t("in fit","参与拟合","使用","사용")).foregroundStyle(.secondary)
    }
    @ViewBuilder private var posterior:some View{
        AnalysisCard{
            let profile=fit["profile"] as? [Record] ?? []
            let ip=number((fit["ip"] as? Record)?["mean"])
            let nodes=(lib["ip"] as? [Double] ?? [])+[607.5]
            let k=nodes.indices.min{abs(nodes[$0]-ip)<abs(nodes[$1]-ip)} ?? 0
            let surfaces=lib["contours"] as? [[[[Double]]]] ?? []
            HStack(spacing:14){
                VStack{
                    Text("R–Z  ·  \(fmtA(nodes[k])) kA").font(.caption)
                    CrossA(wall:lib["limiter"] as? [[Double]] ?? [],probes:lib["pickup_rz"] as? [[Double]] ?? [],loops:lib["loop_rz"] as? [[Double]] ?? [],contours:surfaces.indices.contains(k) ? surfaces[k]:[],chords:lib["chord_r"] as? [Double] ?? [],points:lib["points"] as? [Double] ?? [])
                }.frame(width:120)
                VStack(alignment:.leading){
                    Text("nₑ  /  10¹⁹ m⁻³    ·    95%").font(.headline)
                    Chart(profile.indices,id:\.self){i in
                        let p=profile[i]
                        AreaMark(x:.value("ψₙ",number(p["psi"])),yStart:.value("−",number(p["lo"])),yEnd:.value("+",number(p["hi"]))).foregroundStyle(ocean.opacity(0.18))
                        LineMark(x:.value("ψₙ",number(p["psi"])),y:.value("nₑ",number(p["mean"]))).foregroundStyle(ocean)
                    }.chartXAxisLabel("ψₙ")
                }
            }.frame(height:208)
        }
        AnalysisCard{
            HStack{
                Text(t("Posterior","边缘后验分布","事後分布","사후 분포")).font(.headline)
                Spacer()
                Text(t("Mean · 95% interval","均值 · 95% 可信区间","平均 · 95% 信用区間","평균 · 95% 신용구간")).foregroundStyle(.secondary)
            }
            ForEach(["ip","n0","power"],id:\.self){key in
                let m=fit[key] as? Record ?? [:]
                let p=m["p"] as? [Double] ?? []
                HStack {
                    Text(key=="ip" ? "Iₚ / kA" : key=="n0" ? "n₀ / 10¹⁹ m⁻³":"α").frame(width:92,alignment:.leading)
                    Canvas{ctx,s in
                        guard p.count>1 else{return}
                        var a=p;a[0]*=2;a[p.count-1]*=2
                        let peak=max(a.max() ?? 1,1e-16)
                        var line=Path()
                        for j in a.indices {
                            let xy=CGPoint(x:s.width*Double(j)/Double(a.count-1),y:s.height*(1-a[j]/peak)+1)
                            if j==0 {line.move(to:xy)}else{line.addLine(to:xy)}
                        }
                        ctx.stroke(line,with:.color(ocean),lineWidth:1.5)
                        line.addLine(to:CGPoint(x:s.width,y:s.height));line.addLine(to:CGPoint(x:0,y:s.height));line.closeSubpath()
                        ctx.fill(line,with:.color(ocean.opacity(0.14)))
                    }.frame(height:33)
                    VStack(alignment:.trailing){
                        Text(fmtA(m["mean"])).bold()
                        Text(fmtA(m["lo"])+" – "+fmtA(m["hi"])).font(.caption)
                    }.frame(width:108,alignment:.trailing)
                }
            }
            let g=fit["gain"] as? Record ?? [:],b=fit["offset"] as? Record ?? [:]
            Text("g = \(fmtA(g["mean"])) ± \(fmtA(g["sd"],3))     b = \(fmtA(b["mean"])) ± \(fmtA(b["sd"],3))").foregroundStyle(ocean)
            if solver.data["warning"] as? Bool == true {Text(t("Check grid resolution and prior limits.","请检查网格分辨率与先验范围。","格子間隔と事前範囲を確認してください。","격자 해상도와 사전 범위를 확인하세요.")).foregroundStyle(copper)}
        }
    }
    private var channels:some View{
        let pred=fit["prediction"] as? [Record] ?? []
        return AnalysisCard{
            HStack{
                Text(t("Channel validation","通道预测检验","チャンネル検証","채널 검증")).font(.headline)
                Spacer()
                Button(t("Default holdouts","恢复留出通道","既定の検証用設定","기본 검증 채널")){state.mask=maskA}
            }
            Grid(alignment:.trailing,horizontalSpacing:12,verticalSpacing:8){
                headerA(lang)
                ForEach(rows.indices,id:\.self){j in
                    let r=rows[j],v=pred[j]
                    GridRow {
                        Toggle(r["name"] as? String ?? "",isOn:$state.mask[j]).gridColumnAlignment(.leading)
                        Text(r["unit"] as? String ?? "")
                        Text(fmtA(r["value"],6))
                        Text(fmtA(r["sigma"]))
                        Text(fmtA(v["value"],6))
                        Text(fmtA(v["sd"]))
                        Text(fmtA(v["z"],3)).foregroundStyle(!state.mask[j] && abs(number(v["z"]))>=2 ? copper:navy)
                    }
                }
            }.font(.system(size:12)).textSelection(.enabled)
        }
    }
}
private func headerA(_ l:AppLanguage)->some View{
    GridRow{
        Text(l.t("Channel","通道","チャンネル","채널"))
        Text(l.t("Unit","单位","単位","단위"))
        Text(l.t("Reading","观测","観測","관측"))
        Text("σ")
        Text(l.t("Prediction","预测","予測","예측"))
        Text("σₚ")
        Text("z")
    }.font(.caption.bold()).foregroundStyle(.secondary)
}

private struct MapA:View {
    let title:String,field:[[Any]],r:[Double],z:[Double],wall:[[Double]],lo:Double,hi:Double
    let uncertainty:Bool
    private func color(_ v:Double)->Color{
        let t=max(0,min(1,(v-lo)/(hi-lo)))
        if uncertainty{return Color(red:1-0.55*t,green:0.96-0.83*t,blue:0.83-0.78*t)}
        if v<0 { return Color(red:0.89-0.58*(1-t),green:0.92-0.55*(1-t),blue:0.98) }
        let k=sqrt(v/hi)
        return Color(red:0.9-0.86*k,green:0.96-0.7*k,blue:0.95-0.64*k)
    }
    var body:some View{
        VStack {
            Text(title).font(.headline)
            Canvas {ctx,s in
                guard r.count>1,z.count>1 else{return}
                let scale=min((s.width-15)/2.0,(s.height-10)/3.2)
                func pt(_ x:Double,_ y:Double)->CGPoint {
                    CGPoint(x:s.width/2+(x-1)*scale,y:s.height/2-y*scale)
                }
                let dx=scale*(r[1]-r[0]),dy=scale*(z[1]-z[0])
                for j in field.indices {
                    for i in field[j].indices {
                        let v=number(field[j][i]);if !v.isFinite {continue}
                        let p=pt(r[i],z[j])
                        let rect=CGRect(x:p.x-dx/2,y:p.y-dy/2,width:dx+0.35,height:dy+0.35)
                        ctx.fill(Path(rect),with:.color(color(v)))
                    }
                }
                var path=Path();path.addLines(wall.map{pt($0[0],$0[1])});path.closeSubpath()
                ctx.stroke(path,with:.color(navy.opacity(0.55)),lineWidth:1)
            }.frame(height:240)
            LinearGradient(colors:(0...32).map{color(lo+(hi-lo)*Double($0)/32)},startPoint:.leading,endPoint:.trailing).frame(height:7)
            HStack{Text(fmtA(lo,3));Spacer();Text("MA/m²").foregroundStyle(.secondary);Spacer();Text(fmtA(hi,3))}.font(.caption)
        }.frame(maxWidth:.infinity)
    }
}
private struct TomoState:Equatable{
    var mask=[Bool]()
    var strings=[String]()
    var scale=1.0
    var readings:[Double]?{
        let values=strings.compactMap{Double($0)}.filter{abs($0)<1e5}
        return !values.isEmpty && strings.count==values.count ? values:nil
    }
}
struct TomographyView: View {
    let lang:AppLanguage
    let lab:NativeEngine
    @State private var state=TomoState()
    @StateObject private var solver=SolverA()
    private var t:(String,String,String,String)->String {lang.t}
    private var data:Record{lab.bundle["tomography"] as? Record ?? [:]}
    private var channels:[Record]{data["channels"] as? [Record] ?? []}
    private var result:Record{solver.data["result"] as? Record ?? [:]}
    private func mask(_ key:String)->[Bool]{(data["modes"] as? [String:Record])?[key]?["used"] as? [Bool] ?? []}
    private func reset(){state=TomoState(mask:mask("joint"),strings:channels.map{String(number($0["obs"]))})}
    var body:some View{
        AnalysisPage{
            HStack{
                Text(t("Current tomography","电流层析","電流トモグラフィ","전류 단층촬영")).font(.title2.bold())
                Spacer()
                Button(t("Reset","恢复示例","初期化","초기화"),action:reset)
                Button(t("Save JSON","保存 JSON","JSON 保存","JSON 저장")){
                    storeA("current.json",lang){try JSONSerialization.data(withJSONObject:solver.data,options:[.prettyPrinted,.sortedKeys])}
                }.buttonStyle(.borderedProminent).disabled(solver.busy || result.isEmpty || state.readings==nil)
            }
            Text(t("Known core boundary · Background field subtracted","已知核心边界 · 已扣除背景磁场","既知のコア境界 · 背景磁場は除去済み","알려진 코어 경계 · 배경 자기장 제거")).foregroundStyle(.secondary)
            AnalysisCard{
                HStack{
                    ForEach(["pickup","flux","joint"],id:\.self){key in
                        let label=key=="pickup" ? t("Probes","磁探针","プローブ","탐침"):key=="flux" ? t("Loops","磁通环","ループ","루프"):t("Joint","联合","統合","통합")
                        Button(label){state.mask=mask(key)}.foregroundStyle(state.mask==mask(key) ? ocean:navy).bold(state.mask==mask(key))
                    }
                    Spacer()
                    Text(t("Prior σ","先验 σ","事前 σ","사전 σ")+" × "+fmtA(state.scale))
                    Slider(value:$state.scale,in:0.25...2.5,step:0.05).frame(maxWidth:160)
                }
                if !result.isEmpty {
                    VStack(spacing:12){summary}
                        .opacity(state.readings==nil ? 0 : (solver.busy ? 0.25:1))
                        .overlay {if solver.busy {ProgressView().controlSize(.small)}}
                }
                if state.readings==nil {
                    Text(t("Use finite readings with |x| < 10⁵.","请输入绝对值小于 10⁵ 的有限读数。","絶対値が 10⁵ 未満の数値を入力してください。","절댓값이 10⁵ 미만인 유한값을 입력하세요.")).foregroundStyle(copper)
                }else if result.isEmpty {BusyA(failed:solver.failed,lang:lang)}
            }
            if state.mask.count==channels.count && !channels.isEmpty {table}
        }.onAppear{if state.mask.isEmpty {reset()}}
        .onChange(of:state){_,v in
            if let values=v.readings {solver.run(lab,"tomo",["values":values,"used":v.mask,"scale":v.scale])}
        }
    }
    @ViewBuilder private var summary:some View{
        HStack {
            StatA("Iₚ  ±  1σ",fmtA(result["ip"])+" ± "+fmtA(result["ip_sd"])+" kA")
            StatA(t("Relative error","相对误差","相対誤差","상대 오차"), result["nrmse"] is NSNull ? "—":fmtA(number(result["nrmse"])*100)+"%")
            let used=state.mask.filter{$0}.count
            StatA(t("Fitted channels","拟合通道","使用チャンネル","사용 채널"),used==0 ? t("Prior only","仅先验","事前のみ","사전만"):"\(used) / \(channels.count)")
        }
        Divider()
        let truth=data["truth"] as? [[Any]] ?? [],mean=result["mean"] as? [[Any]] ?? [],sd=result["sd"] as? [[Any]] ?? []
        let values=(truth+mean).flatMap{$0}.compactMap{$0 as? Double}
        let floor=min(-0.25,values.min() ?? 0),ceiling=max(1,values.max() ?? 1)
        let sdMax=max(0.05,sd.flatMap{$0}.compactMap{$0 as? Double}.max() ?? 0)
        HStack(spacing:22){
            let titles=[t("Synthetic truth","合成真值","合成真値","합성 참값"),t("Posterior mean","后验均值","事後平均","사후 평균"),t("Uncertainty · σ","不确定性 · σ","不確かさ · σ","불확실성 · σ")]
            ForEach(0..<3,id:\.self){j in
                MapA(title:titles[j],field:[truth,mean,sd][j],r:data["r"] as? [Double] ?? [],z:data["z"] as? [Double] ?? [],wall:data["limiter"] as? [[Double]] ?? [],lo:j==2 ? 0:floor,hi:j==2 ? sdMax:ceiling,uncertainty:j==2)
            }
        }
    }
    private var table:some View{
        let valid=state.readings != nil && !solver.busy
        let pred=result["pred"] as? [Double] ?? [],unc=result["pred_sd"] as? [Double] ?? [],scores=result["zscore"] as? [Double] ?? []
        return AnalysisCard{
            Grid(alignment:.trailing,horizontalSpacing:12,verticalSpacing:7){
                headerA(lang)
                ForEach(channels.indices,id:\.self){j in
                    let c=channels[j]
                    GridRow{
                        Toggle(c["name"] as? String ?? "",isOn:$state.mask[j]).gridColumnAlignment(.leading)
                        Text(c["unit"] as? String ?? "")
                        TextField("0",text:$state.strings[j]).frame(width:130).textFieldStyle(.roundedBorder)
                        Text(fmtA(c["noise"]))
                        if valid && pred.indices.contains(j){
                            Text(fmtA(pred[j],6));Text(fmtA(unc[j]))
                            Text(fmtA(scores[j],3)).foregroundStyle(abs(scores[j])>=2 && !state.mask[j] ? copper:navy)
                        }else{Text("—");Text("—");Text("—")}
                    }
                }
            }
        }
    }
}

private struct ArchiveData {
    let id:String,frames:[Int],ms:[Double],residual:[Double?],axis:[Double],variants:[String],wall:[[Double]]
    let names:[[String]],values:[[[Double]]],coords:[[[Double]]]
    var peak:Int {axis.indices.max{axis[$0]<axis[$1]} ?? 0}
    var missing:Int {residual.filter{$0==nil}.count}
    var passed:Int {residual.compactMap{$0}.filter{$0<=1e-6}.count}
    init?(_ id:String,_ d:Record){
        self.id=id
        let kinds=["pickup","floop"]
        self.frames=d["frames"] as? [Int] ?? []
        self.ms=d["ms"] as? [Double] ?? []
        self.residual=(d["residual"] as? [Any] ?? []).map{$0 as? Double}
        self.axis=d["axis_cm"] as? [Double] ?? []
        self.variants=d["variant"] as? [String] ?? []
        self.wall=d["limiter"] as? [[Double]] ?? []
        self.names=kinds.map{d[$0+"_names"] as? [String] ?? []}
        self.values=kinds.map{d[$0] as? [[Double]] ?? []}
        self.coords=kinds.map{d[$0+"_pos"] as? [[Double]] ?? []}
        let n=frames.count
        guard n>=2,[ms.count,axis.count,variants.count,residual.count].allSatisfy({$0==n}),
              names.indices.allSatisfy({ !names[$0].isEmpty && values[$0].count==names[$0].count && coords[$0].count==names[$0].count }),
              coords.joined().allSatisfy({$0.count>=2}),values.joined().allSatisfy({$0.count==n}) else{return nil}
    }
}
struct ArchiveView:View {
    let lang:AppLanguage
    let lab:NativeEngine
    @State private var devices=[ArchiveData]()
    @State private var id="T1P_037"
    @State private var kind=0
    @State private var selected=0
    @State private var frame=30
    @State private var relative=true
    private var t:(String,String,String,String)->String {lang.t}
    var body:some View{
        AnalysisPage{
            if let d=devices.first(where:{$0.id==id}) ?? devices.first {
                let j=min(selected,d.names[kind].count-1)
                let i=min(frame,d.ms.count-1)
                HStack{
                    Text(t("T1 magnetic archive","T1 磁诊断序列","T1 磁気診断記録","T1 자기 진단 기록")).font(.title2.bold())
                    Spacer()
                    Button(t("Save channel CSV","导出通道 CSV","チャンネル CSV 保存","채널 CSV 저장")){
                        save(d,j)
                    }.buttonStyle(.borderedProminent)
                }
                AnalysisCard{
                    HStack{
                        Picker(t("Device","装置","装置","장치"),selection:$id){
                            ForEach(devices,id:\.id){Text($0.id).tag($0.id)}
                        }.frame(maxWidth:158)
                        Picker("B / ψ",selection:$kind){
                            Text(t("Probe","磁探针","プローブ","자기 탐침")).tag(0)
                            Text(t("Loop","磁通环","ループ","자속 루프")).tag(1)
                        }.labelsHidden().pickerStyle(.segmented).frame(maxWidth:160)
                        Picker(t("Channel","通道","チャンネル","채널"),selection:Binding(get:{j},set:{selected=$0})){
                            ForEach(d.names[kind].indices,id:\.self){k in Text(d.names[kind][k]).tag(k)}
                        }.labelsHidden().frame(maxWidth:155)
                        Spacer()
                        Toggle(t("Relative to first","相对首帧","初期値との差","첫 프레임 대비"),isOn:$relative)
                    }
                    Divider()
                    detail(d,j,i)
                }
                quality
            }else{BusyA(failed:true,lang:lang)}
        }.onAppear {
            guard devices.isEmpty else{return}
            let entries=lab.bundle["t1"] as? [String:Record] ?? [:]
            devices=entries.keys.sorted().compactMap{ArchiveData($0,entries[$0] ?? [:])}
        }
    }
    private func save(_ d:ArchiveData,_ j:Int){
        let unit=kind==0 ? "T":"Wb_per_rad",raw=d.values[kind][j],name=d.names[kind][j]
        var lines=["device,channel,frame,time_ms,value_\(unit),delta_\(unit),residual,axis_distance_cm,variant"]
        for i in d.frames.indices {
            let status=d.residual[i].map{String($0)} ?? ""
            let fields=[d.id,name,String(d.frames[i]),String(d.ms[i]),String(raw[i]),String(raw[i]-raw[0]),status,String(d.axis[i]),d.variants[i]]
            lines.append(fields.joined(separator:","))
        }
        storeA(d.id+"-"+name+".csv",lang){Data((lines+[""]).joined(separator:"\n").utf8)}
    }
    @ViewBuilder private func detail(_ d:ArchiveData,_ j:Int,_ i:Int)->some View{
        let pos=d.coords[kind][j],raw=d.values[kind][j].map{$0*1000}
        let unit=kind==0 ? "mT":"mWb/rad"
        let values=raw.map{$0-(relative ? raw[0]:0)}
        let low=values.min() ?? 0,high=values.max() ?? 1
        let pad=max((high-low)*0.09,1e-8)
        HStack(spacing:24){
            VStack(alignment:.leading){
                Text(unit+"     ·    "+t("Drive starts at 60 ms","60 ms 起驱动","60 ms から駆動","60 ms 구동 시작")).font(.caption).foregroundStyle(.secondary)
                Chart{
                    RuleMark(x:.value("ms",60.0)).foregroundStyle(faint).lineStyle(StrokeStyle(dash:[4,4]))
                    ForEach(values.indices,id:\.self){k in
                        LineMark(x:.value("ms",d.ms[k]),y:.value(unit,values[k])).foregroundStyle(ocean)
                    }
                    RuleMark(x:.value("ms",d.ms[i])).foregroundStyle(copper.opacity(0.65))
                    PointMark(x:.value("ms",d.ms[i]),y:.value(unit,values[i])).foregroundStyle(copper)
                }.chartYScale(domain:(low-pad)...(high+pad)).chartXAxisLabel("ms")
                .chartXSelection(value: Binding<Double?>(get:{nil},set:{p in
                    if let p {frame=d.ms.indices.min{abs(d.ms[$0]-p)<abs(d.ms[$1]-p)} ?? i}
                }))
                HStack{
                    Slider(value:Binding(get:{Double(i)},set:{frame=Int($0.rounded())}),in:0...Double(d.ms.count-1),step:1)
                    Text("\(fmtA(d.ms[i])) ms").frame(width:60)
                }
            }
            VStack{
                CrossA(wall:d.wall,probes:d.coords[0],loops:d.coords[1],focus:pos)
                Text("R \(fmtA(pos[0])) · Z \(fmtA(pos[1])) m").font(.caption)
            }.frame(width:178)
        }.frame(height:228)
        HStack{
            StatA(t("Reading","原始读数","読取値","원래 값")+" / "+unit,fmtA(raw[i],6))
            StatA("Δ / "+unit,fmtA(raw[i]-raw[0],5))
            StatA(t("Residual","求解残差","残差","잔차"),d.residual[i].map{fmtA($0,3)} ?? t("Missing","未记录","未記録","누락"))
            StatA(t("Axis distance","导出轴距","磁軸距離","자기축 거리"),fmtA(d.axis[i])+" cm")
        }
        Text(t("Synthetic data · Frame","合成数据 · 原始帧","合成データ · フレーム","합성 데이터 · 프레임")+" \(d.frames[i])  ·  \(d.variants[i])  ·  Δpp \(fmtA(high-low,5)) \(unit)").font(.caption).foregroundStyle(.secondary)
    }
    private var quality:some View {
        let passed=devices.reduce(0){$0+$1.passed},missing=devices.reduce(0){$0+$1.missing}
        return AnalysisCard {
            Text(t("Quality review","逐台质量核查","品質確認","품질 검토")).font(.headline)
            Text("≤ 10⁻⁶   ·  \(passed)     /     \(missing)   "+t("missing residuals. Axis distances are not independent validation.","帧残差缺失。轴距无法独立验证收敛。","件の残差が未記録。軸距離では独立検証できません。","프레임 잔차 누락. 축 거리는 독립 검증 지표가 아닙니다.")).foregroundStyle(.secondary)
            Grid(alignment:.trailing,horizontalSpacing:23,verticalSpacing:8){
                GridRow{
                    Text(t("Peak frame","跳至最大轴距","最大距離へ","최대 거리로"));Text("B / ψ");Text("≤ 10⁻⁶")
                    Text(t("Missing","缺失","欠損","누락"));Text("Δmax / cm");Text("t / ms")
                }.font(.caption.bold())
                ForEach(devices,id:\.id){d in
                    GridRow{
                        Button(d.id){id=d.id;frame=d.peak}.buttonStyle(.link).bold(id==d.id)
                        Text("\(d.names[0].count) / \(d.names[1].count)")
                        Text("\(d.passed) / \(d.frames.count)")
                        Text("\(d.missing)").foregroundStyle(d.missing>0 ? copper:navy)
                        Text(fmtA(d.axis[d.peak]));Text(fmtA(d.ms[d.peak]))
                    }
                }
            }
        }
    }
}
