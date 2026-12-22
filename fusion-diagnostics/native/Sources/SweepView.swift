import SwiftUI
import Charts
import UniformTypeIdentifiers

private let swInk = Color(red: 0.09, green: 0.19, blue: 0.28)
private let swTeal = Color(red: 0, green: 0.46, blue: 0.43)
private let swBorder = Color(red: 0.86, green: 0.9, blue: 0.92)
private let swAmber = Color(red: 0.64, green: 0.31, blue: 0.05)
let swIDs = ["ts","ece","cxrs","bolo","neutron","sxr"]
private let swVars = [
    "ts":["te0","n0","tsAngle","power"], "ece":["fvac","n0","te0","tau","power"],
    "cxrs":["v0","ti0","viewAngle"], "bolo":["n0","te0","power","reg","zeff"],
    "neutron":["ti0","n0","power","dFraction","exposure"], "sxr":["lowKeV","te0","n0","power","reg","zeff"]
]
private let swRadiation = ["合成功率","重建功率","图像相对误差"]
let swMetrics = [
    "ts":["拟合 Tₑ","拟合 nₑ","输入 Tₑ","输入 nₑ"],
    "ece":["可反演通道","可见区 Tₑ 均方根误差","密度峰处 X2","带宽部分可达"],
    "cxrs":["拟合旋转速度","拟合 Tᵢ","输入旋转速度","输入 Tᵢ"],
    "neutron":["D-D 中子源强","计数反推源强","谱宽反演 Tᵢ","发射加权 Tᵢ"],
    "bolo":swRadiation,"sxr":swRadiation
]
private let swRanges: [String:(Double,Double,Double)] = [
    "n0":(2,6,0.05),"power":(0.65,1.85,0.025),"te0":(0.5,5,0.05),"ti0":(0.5,6,0.05),
    "zeff":(1,4,0.05),"v0":(-150,150,5),"tsAngle":(60,150,1),"viewAngle":(0,65,1),
    "fvac":(0.5,2,0.05),"tau":(0.2,8,0.1),"reg":(0.1,5,0.1),"lowKeV":(0.2,4,0.1),
    "exposure":(10,500,10),"dFraction":(0.5,1,0.01),"noise":(0,3,0.1)
]
let swNames = [
    "ts":"Thomson scattering|汤姆孙散射|トムソン散乱|톰슨 산란",
    "ece":"ECE|电子回旋辐射|電子サイクロトロン放射|전자 사이클로트론 방출",
    "cxrs":"CXRS|电荷交换光谱|荷電交換分光|전하 교환 분광",
    "bolo":"Bolometer|辐射热计|ボロメータ|볼로미터",
    "neutron":"Neutrons|中子诊断|中性子診断|중성자 진단",
    "sxr":"Soft X-rays|软 X 射线|軟 X 線|연질 X선",
    "n0":"Core n₀|中心密度 n₀|中心密度 n₀|중심 밀도 n₀",
    "power":"Density index α|密度指数 α|密度指数 α|밀도 지수 α",
    "te0":"Core Tₑ|中心 Tₑ|中心 Tₑ|중심 Tₑ","ti0":"Core Tᵢ|中心 Tᵢ|中心 Tᵢ|중심 Tᵢ",
    "zeff":"Effective charge|有效电荷|実効電荷|유효 전하","v0":"Core velocity|中心旋转速度|中心回転速度|중심 회전 속도",
    "tsAngle":"Scattering angle|散射角|散乱角|산란각","viewAngle":"Viewing angle|观测夹角|観測角|관측각",
    "fvac":"Field F|环向场参数 F|磁場係数 F|자기장 계수 F",
    "tau":"Optical depth|中心光学厚度|光学的厚さ|광학 깊이","reg":"Smoothing|平滑权重|平滑化係数|평활 계수",
    "lowKeV":"Energy threshold|能量下限|下限エネルギー|최저 에너지",
    "exposure":"Exposure|积分时间|積分時間|적분 시간","dFraction":"D fraction|氘离子比|重水素比|중수소 비율",
    "noise":"Noise|噪声倍数|ノイズ倍率|잡음 배율",
    "拟合 Tₑ":"Fitted Tₑ|拟合 Tₑ|推定 Tₑ|추정 Tₑ","拟合 nₑ":"Fitted nₑ|拟合 nₑ|推定 nₑ|추정 nₑ",
    "输入 Tₑ":"Input Tₑ|输入 Tₑ|入力 Tₑ|입력 Tₑ","输入 nₑ":"Input nₑ|输入 nₑ|入力 nₑ|입력 nₑ",
    "可反演通道":"Usable channels|可反演通道|有効チャネル数|유효 채널 수",
    "可见区 Tₑ 均方根误差":"Visible Tₑ RMSE|可见区 Tₑ 均方根误差|可視域 Tₑ RMSE|가시 영역 Tₑ RMSE",
    "密度峰处 X2":"X2 at peak nₑ|密度峰处 X2|密度最大点 X2|밀도 피크 X2",
    "带宽部分可达":"Partial channels|部分可达通道|部分通過数|부분 통과 채널",
    "拟合旋转速度":"Fitted velocity|拟合旋转速度|推定回転速度|추정 회전 속도",
    "输入旋转速度":"Input velocity|输入旋转速度|入力回転速度|입력 회전 속도",
    "拟合 Tᵢ":"Fitted Tᵢ|拟合 Tᵢ|推定 Tᵢ|추정 Tᵢ","输入 Tᵢ":"Input Tᵢ|输入 Tᵢ|入力 Tᵢ|입력 Tᵢ",
    "合成功率":"Input power|合成功率|入力放射電力|입력 방사 전력","重建功率":"Reconstructed power|重建功率|再構成電力|재구성 전력",
    "图像相对误差":"Image error|图像相对误差|画像相対誤差|영상 상대 오차",
    "D-D 中子源强":"D-D source|D-D 中子源强|D-D 中性子源強度|D-D 중성자원 세기",
    "计数反推源强":"Inferred source|计数反推源强|推定中性子源強度|추정 중성자원 세기",
    "谱宽反演 Tᵢ":"Inferred Tᵢ|谱宽反演 Tᵢ|推定 Tᵢ|추정 Tᵢ",
    "发射加权 Tᵢ":"Weighted Tᵢ|发射加权 Tᵢ|放射加重 Tᵢ|방출 가중 Tᵢ"
]
let swUnits = [
    "n0":"10¹⁹ m⁻³","te0":"keV","ti0":"keV","v0":"km/s","tsAngle":"°","viewAngle":"°","fvac":"T·m",
    "lowKeV":"keV","exposure":"ms","noise":"×","reg":"×","拟合 Tₑ":"keV","拟合 nₑ":"10¹⁹ m⁻³",
    "输入 Tₑ":"keV","输入 nₑ":"10¹⁹ m⁻³","可见区 Tₑ 均方根误差":"keV","密度峰处 X2":"GHz",
    "拟合旋转速度":"km/s","输入旋转速度":"km/s","拟合 Tᵢ":"keV","输入 Tᵢ":"keV","合成功率":"W",
    "重建功率":"W","图像相对误差":"%","D-D 中子源强":"s⁻¹","计数反推源强":"s⁻¹","谱宽反演 Tᵢ":"keV","发射加权 Tᵢ":"keV"
]
private func swFmt(_ d: Double?) -> String { d.map { String(format:"%.6g",$0) } ?? "—" }

private struct SweepRun {
    var seed: UInt32
    var values: [String:Double]
    var warning: String
}
private struct SweepPoint: Identifiable {
    var x:Double
    var runs:[SweepRun]
    var id:Double { x }
    func stats(_ metric:String) -> SweepStats {
        let valid = runs.filter { $0.values[metric] != nil }
        let values = valid.compactMap { $0.values[metric] }
        let n = values.count
        let m = values.reduce(0,+) / Double(max(n,1))
        let sd = n > 1 ? sqrt(values.reduce(0.0) { $0 + ($1-m)*($1-m) } / Double(n-1)) : nil
        return SweepStats(x:x, mean:n>0 ? m : nil, sd:sd, valid:n, seed:valid.first?.seed,
                          warning:Set(runs.map(\.warning)).sorted().joined())
    }
}
private struct SweepStats: Identifiable {
    let x: Double
    let mean, sd: Double?
    let valid:Int
    let seed:UInt32?
    var warning:String
    var group=0
    var id:Double { x }
}

private struct SweepPlot: View {
    let rows:[SweepStats]
    let domain:ClosedRange<Double>
    @Binding var selection:Double?
    private var vertical:ClosedRange<Double> {
        let values = rows.flatMap { r -> [Double] in
            guard let mean = r.mean else { return [] }
            return [mean-(r.sd ?? 0), mean+(r.sd ?? 0)]
        }
        let lo=values.min() ?? 0, hi=values.max() ?? 1
        let gap = hi == lo ? max(0.05*abs(hi),0.01) : (hi-lo)*0.08
        return (lo-gap)...(hi+gap)
    }
    var body: some View {
        Chart(rows) { row in
            if let value=row.mean {
                if let sd=row.sd {
                    RuleMark(x:.value("x",row.x),yStart:.value("−σ",value-sd),yEnd:.value("+σ",value+sd))
                        .foregroundStyle(.blue.opacity(0.5))
                }
                LineMark(x:.value("x",row.x),y:.value("y",value),series:.value("g",row.group))
                    .foregroundStyle(swTeal)
                PointMark(x:.value("x",row.x),y:.value("y",value))
                    .foregroundStyle(selection==row.x ? swInk : swTeal)
                    .symbolSize(selection==row.x ? 80 : rows.count>35 ? 10 : 28)
            }
            if row.x==selection {
                RuleMark(x:.value("x",row.x)).lineStyle(StrokeStyle(lineWidth:1,dash:[4,3])).foregroundStyle(swInk.opacity(0.5))
            }
        }
        .chartXScale(domain:domain,range:.plotDimension(startPadding:12,endPadding:15)).chartYScale(domain:vertical)
        .chartYAxis { AxisMarks(position:.leading,values:.automatic(desiredCount:5)) { tick in
            AxisGridLine().foregroundStyle(swBorder)
            AxisValueLabel { Text(swFmt(tick.as(Double.self))) }
        } }
        .chartOverlay { proxy in
            GeometryReader { geometry in
                Color.clear.contentShape(Rectangle()).gesture(DragGesture(minimumDistance:0).onChanged { p in
                    guard let frame=proxy.plotFrame, let x:Double=proxy.value(atX:p.location.x-geometry[frame].minX) else { return }
                    selection=rows.min {abs($0.x-x)<abs($1.x-x)}?.x
                })
            }
        }
    }
}

struct SweepView: View {
    let lang: AppLanguage
    let lab: NativeEngine
    let currentID:String
    let params:[String:Double]
    let apply:(String,[String:Double])->Void
    @State private var base:[String:Double]=[:]
    @State private var instrument="ece"
    @State private var variable="fvac"
    @State private var metric="可反演通道"
    @State private var start="0.5"
    @State private var end="2"
    @State private var count="11"
    @State private var seed="42"
    @State private var reps=1
    @State private var rows:[SweepPoint]=[]
    @State private var selection:Double?
    @State private var job:Task<Void,Never>?
    @State private var ticket=UUID()
    @State private var failed=false
    @State private var expanded=false

    private func word(_ key:String) -> String {
        let a=swNames[key]?.components(separatedBy:"|") ?? []
        return a.count==4 ? lang.t(a[0],a[1],a[2],a[3]) : key
    }
    private func axis(_ key:String)->String {
        word(key)+(swUnits[key].map { " / "+$0 } ?? "")
    }
    private var busy:Bool { job != nil }
    private var variables:[String] { (swVars[instrument] ?? []) + ["noise"] }
    private var metrics:[String] { swMetrics[instrument] ?? [] }
    private var range:(Double,Double,Double) { swRanges[variable] ?? (0,1,1) }
    private var grid:[Double] {
        let (min,max,step)=range
        guard let lo=Double(start), let hi=Double(end), let n=Int(count),
              lo>=min,hi<=max,lo<hi,(2...101).contains(n),UInt32(seed) != nil else { return [] }
        let a=((lo-min)/step).rounded(),b=((hi-min)/step).rounded()
        guard abs(lo-min-step*a)<1e-8, abs(hi-min-step*b)<1e-8,b-a>=Double(n-1) else { return [] }
        return (0..<n).map { idx in
            let tick=a+((b-a)*Double(idx)/Double(n-1)).rounded()
            return ((min+tick*step)*1000000).rounded()/1000000
        }
    }
    private var stats:[SweepStats] {
        var group=0
        return rows.map {
            var s=$0.stats(metric)
            if s.mean==nil { group+=1 }
            s.group=group
            return s
        }
    }
    private func choose(_ key:String){
        variable=key
        let (lo,hi,step)=range
        start=swFmt(lo); end=swFmt(hi)
        let size=Int(((hi-lo)/step).rounded())
        count=String(1+([10,15,12,9,8,7,6,5].first{size % $0 == 0} ?? 10))
        let alt=(instrument=="ts" && key=="n0") || (instrument=="cxrs" && key=="ti0") || (instrument=="ece" && key=="te0")
        metric=metrics[key=="reg" || key=="exposure" ? 2 : alt ? 1 : 0]
        reset()
    }
    private func reset(){ rows=[];selection=nil;failed=false }
    private func load(_ id:String){
        instrument=swIDs.contains(id) ? id : "ece"
        base=params;seed=String(UInt32(exactly:params["seed"] ?? 42) ?? 42)
        reps=1;choose(variables[0])
    }
    private func stop(){ ticket=UUID();job?.cancel();job=nil }
    private func run(){
        let xs=grid, key=variable, id=instrument, times=reps, engine=lab, initial=base
        guard !xs.isEmpty, let first=UInt32(seed),!busy else {return}
        reset()
        let token=UUID(); ticket=token
        job=Task.detached(priority:.userInitiated){
            for x in xs {
                var runs=[SweepRun]()
                for j in 0..<times {
                    if Task.isCancelled {return}
                    let value=first &+ (UInt32(j) &* 0x9e3779b9)
                    var p=initial;p[key]=x;p["seed"]=Double(value)
                    do {
                        let result=try engine.call("metrics",["id":id,"params":p])
                        var values=[String:Double]()
                        for m in result["metrics"] as? [[String:Any]] ?? [] {
                            if let label=m["label"] as? String,let v=m["value"] as? Double,v.isFinite {values[label]=v}
                        }
                        runs.append(SweepRun(seed:value,values:values,warning:result["warning"] as? String ?? ""))
                    }catch{ runs.append(SweepRun(seed:value,values:[:],warning:"failed")) }
                }
                let point=SweepPoint(x:x,runs:runs)
                await MainActor.run {
                    guard ticket==token else { return }
                    rows.append(point)
                    if selection==nil && point.stats(metric).valid>0 { selection=x }
                }
            }
            await MainActor.run {if ticket==token {job=nil}}
        }
    }
    private func warning(_ s:SweepStats, repeats:Int?=nil)->String{
        let w=s.warning,t=lang.t
        var list=[String]()
        if w.contains("failed") {list.append(t("Run failed","计算失败","計算失敗","계산 실패"))}
        if w.contains("截止"){list.append(t("Cutoff","存在截止","遮断あり","차단 발생"))}
        if w.contains("假设磁场"){list.append(t("Assumed field","假设磁场","仮定磁場","가정 자기장"))}
        if w.contains("触及边界"){list.append(t("Fit at bound","拟合触界","推定限界","추정 경계"))}
        if w.contains("高温"){list.append(t("High Tₑ","高温近似","高温近似","고온 근사"))}
        if w.contains("信噪比"){list.append(t("Low SNR","低信噪比","低 S/N","낮은 SNR"))}
        if w.contains("计数"){list.append(t("Low counts","计数不足","低計数","낮은 계수"))}
        if w.contains("热展宽"){list.append(t("Unresolved","未分辨热展宽","幅未分離","폭 미분해"))}
        if !w.isEmpty && list.isEmpty {list.append(t("Weak signal","弱信号","微弱信号","약한 신호"))}
        if s.valid<(repeats ?? reps) {list.append(t("Missing","有缺失","欠測","누락"))}
        return list.joined(separator:" · ")
    }
    private func export(){
        let panel=NSSavePanel()
        panel.allowedContentTypes=[.commaSeparatedText]
        panel.nameFieldStringValue="Greatsage-scan-"+instrument+"-"+variable+".csv"
        guard panel.runModal() == .OK,let url=panel.url else {return}
        var csv="\u{FEFF}diagnostic,variable,x,unit,observable,output_unit,mean,sample_sd,valid,repeats,repeat,seed,result,warning,status,configuration_json\r\n"
        func number(_ x:Double?)->String {x.map{String($0)} ?? ""}
        do {
            for row in rows{
                let s=row.stats(metric)
                for (i,r) in row.runs.enumerated(){
                    var p=base;p[variable]=row.x;p["seed"]=Double(r.seed)
                    let settings=try JSONSerialization.data(withJSONObject:p,options:.sortedKeys)
                    let cells=[instrument,variable,String(row.x),swUnits[variable] ?? "",word(metric),swUnits[metric] ?? "",
                        number(s.mean),number(s.sd),String(s.valid),String(reps),String(i+1),String(r.seed),number(r.values[metric]),
                        warning(SweepPoint(x:row.x,runs:[r]).stats(metric), repeats:1),rows.count==grid.count ? "complete":"partial",String(decoding:settings,as:UTF8.self)]
                    csv+=cells.map{"\""+$0.replacingOccurrences(of:"\"",with:"\"\"")+"\""}.joined(separator:",")+"\r\n"
                }
            }
            try csv.write(to:url,atomically:true,encoding:.utf8)
        } catch {failed=true}
    }
    private func field(_ title:String,_ binding:Binding<String>)->some View {
        VStack(alignment:.leading,spacing:4){
            Text(title).foregroundStyle(.secondary)
            TextField(title,text:binding).monospacedDigit().onChange(of:binding.wrappedValue){_,_ in reset()}
        }
    }
    private var controls:some View {
        let t=lang.t
        let (min,max,step)=range
        return VStack(alignment:.leading,spacing:12){
            VStack(alignment:.leading,spacing:11){
                Text(t("Diagnostic","诊断方法","診断","진단")).fontWeight(.semibold)
                Picker("",selection:Binding(get:{instrument},set:{instrument=$0; choose(variables[0])})){
                    ForEach(swIDs,id:\.self){Text(word($0)).tag($0)}
                }.labelsHidden().frame(maxWidth:.infinity)
                Text(t("Sweep variable","扫描变量","掃引変数","스캔 변수")).fontWeight(.semibold)
                Picker("",selection:Binding(get:{variable},set:choose)){
                    ForEach(variables,id:\.self){Text(axis($0)).tag($0)}
                }.labelsHidden().frame(maxWidth:.infinity)
                HStack{
                    field(t("Start","起点","開始","시작"),$start)
                    field(t("End","终点","終了","종료"),$end)
                }
                Text("\(swFmt(min)) – \(swFmt(max))    ·    Δ \(swFmt(step))").foregroundStyle(.secondary)
                HStack{
                    field(t("Points","点数","点数","지점 수"),$count)
                    VStack(alignment:.leading,spacing:4){
                        Text(t("Repeats","重复次数","反復数","반복 수")).foregroundStyle(.secondary)
                        Picker("",selection:$reps){ForEach([1,3,5,10],id:\.self){Text("\($0) ×").tag($0)}}
                            .labelsHidden().frame(width:92).onChange(of:reps){_,_ in reset()}
                    }
                }
                field(t("Initial seed","初始随机种子","初期シード","초기 시드"),$seed)
                Text(t("Matched noise seeds at each point.","各点共用相同的噪声种子序列。","各点に同じシード列を使用。","각 지점에 같은 시드 열을 사용합니다."))
                    .font(.caption).foregroundStyle(.secondary)
            }.disabled(busy)
            if grid.isEmpty {
                Text(t("Check step, 2–101 distinct points and 32-bit seed.","请核对步长、2–101 个不同点及有效种子。","刻み幅、2–101 個の点とシードを確認。","간격, 2–101개 지점 및 시드를 확인하세요.")).foregroundStyle(swAmber)
            }
            Button(action:{busy ? stop() : run()}){
                Label(busy ? t("Stop","停止并保留","停止","정지") : t("Run sweep","运行扫描","掃引を実行","스캔 실행"),systemImage:busy ? "stop.fill":"play.fill")
                    .frame(maxWidth:.infinity)
            }.buttonStyle(.plain).fontWeight(.semibold).foregroundStyle(.white)
                .padding(.vertical,9).background(grid.isEmpty ? Color.gray : busy ? swAmber : swTeal,in:RoundedRectangle(cornerRadius:7)).disabled(grid.isEmpty)
            DisclosureGroup(t("Fixed inputs","固定输入","固定値","고정값"),isExpanded:$expanded){
                ForEach(variables.filter{$0 != variable},id:\.self){ key in
                    HStack{Text(word(key));Spacer();Text(swFmt(base[key])+" "+(swUnits[key] ?? ""))}.font(.caption)
                }
            }
        }.swBox()
    }
    private var plot:some View {
        let t=lang.t
        let values=stats
        let item=values.first{$0.x==selection}
        let domain=(grid.first ?? range.0)...(grid.last ?? range.1)
        return VStack(alignment:.leading,spacing:10){
            HStack{
                Text(t("Response","响应曲线","応答曲線","응답 곡선")).font(.headline)
                Spacer()
                Picker("",selection:$metric){ForEach(metrics,id:\.self){Text(axis($0)).tag($0)}}
                    .labelsHidden().frame(maxWidth:265)
                    .onChange(of:metric){_,_ in
                        if !stats.contains(where:{$0.x==selection && $0.valid>0}){selection=stats.first{$0.valid>0}?.x}
                    }
            }
            HStack{
                Text(busy ? t("Running","计算中","実行中","실행 중") : rows.isEmpty ? t("Ready","待运行","待機中","준비") :
                    rows.count==grid.count ? t("Complete","已完成","完了","완료") : t("Stopped","已停止","停止","중단"))
                ProgressView(value:Double(rows.count),total:Double(Swift.max(1,grid.count))).progressViewStyle(.linear)
                Text("\(rows.count) / \(grid.count)  ·  \(reps)×")
            }.font(.caption).foregroundStyle(.secondary)
            if values.contains(where:{$0.valid>0}) {
                SweepPlot(rows:values,domain:domain,selection:$selection).frame(height:194)
            } else {
                Text(busy ? t("Calculating…","计算中…","計算中…","계산 중…") : rows.isEmpty ? t("Run a sweep to see the curve.","运行扫描以查看曲线。","掃引を実行してください。","스캔을 시작하세요.") :
                        t("No valid values. Try another metric.","当前指标均缺失，请切换指标。","別の指標を選択してください。","다른 지표를 선택하세요."))
                    .foregroundStyle(.secondary).frame(maxWidth:.infinity).frame(height:194)
            }
            Text(axis(variable)).frame(maxWidth:.infinity).font(.caption)
            HStack{
                Text(swFmt(item?.x)+"  →  "+swFmt(item?.mean)+(item?.sd.map{"  ± "+swFmt($0)} ?? ""))
                    .font(.system(.body,design:.rounded).weight(.semibold))
                Spacer()
                Button(t("Replay point","打开选中点","選択点を開く","선택 지점 열기")){
                    guard let item,let first=item.seed else{return}
                    var p=base;p[variable]=item.x;p["seed"]=Double(first)
                    apply(instrument,p)
                }.disabled(item?.seed==nil || busy)
            }.padding(8).background(swTeal.opacity(0.075),in:RoundedRectangle(cornerRadius:7))
            if reps>1{
                Text(t("Mean ± sample SD. Replay uses the first valid seed.","均值 ± 样本标准差，回放首次有效重复。","平均 ± 標本標準偏差。最初の有効値を再生。","평균 ± 표본 표준편차. 첫 유효값을 재생합니다.")).font(.caption).foregroundStyle(.secondary)
            }
            if instrument=="ece" {
                Text(t("Fixed equilibrium. Field changes retune the receiver.","磁平衡保持不变，改变磁场时重设接收通带。","平衡固定。磁場に応じて受信帯域を変更。","평형 고정. 자기장에 따라 수신 대역을 조정합니다.")).font(.caption).foregroundStyle(.secondary)
            }
        }.swBox()
    }
    private var table:some View{
        let t=lang.t
        return VStack(alignment:.leading,spacing:5){
            HStack{
                Text(t("Input","输入","入力","입력")).frame(width:65,alignment:.leading)
                Text(t("Mean","均值","平均","평균")).frame(width:86,alignment:.trailing)
                Text("σ").frame(width:80,alignment:.trailing)
                Text(t("Valid","有效","有効","유효")).frame(width:48)
                Text(t("Quality","质量提示","品質","상태"))
            }.fontWeight(.medium).foregroundStyle(.secondary).padding(.horizontal,6)
            Divider()
            LazyVStack(spacing:0){
                ForEach(stats){s in
                    let note=warning(s)
                    Button(action:{selection=s.x}){
                        HStack{
                            Text(swFmt(s.x)).foregroundStyle(swTeal).frame(width:65,alignment:.leading)
                            Text(swFmt(s.mean)).frame(width:86,alignment:.trailing)
                            Text(swFmt(s.sd)).frame(width:80,alignment:.trailing)
                            Text("\(s.valid)/\(reps)").frame(width:48)
                            Text(note.isEmpty ? "✓" : note).foregroundStyle(note.isEmpty ? swTeal:swAmber)
                            Spacer(minLength:0)
                        }.padding(6).contentShape(Rectangle())
                    }.buttonStyle(.plain).background(s.x==selection ? swTeal.opacity(0.1):Color.clear)
                }
            }
        }.swBox()
    }
    var body:some View{
        let t=lang.t
        return GeometryReader { geo in ScrollView([.horizontal,.vertical]){
            VStack(alignment:.leading,spacing:14){
                HStack{
                    Text(t("Parameter sweep","参数扫描","パラメータ掃引","매개변수 스캔")).font(.title2.bold())
                    Text(swFmt(base["ip"])+" kA · "+t("Synthetic","合成数据","合成データ","합성 데이터")).foregroundStyle(.secondary)
                    Spacer()
                    Button(t("Load current","载入当前设置","現在値を使用","현재 설정 불러오기")){load(currentID)}.disabled(busy)
                    Button(t("Export CSV","导出 CSV","CSV 書き出し","CSV 내보내기")){export()}.disabled(busy||rows.isEmpty)
                }
                if failed {Text(t("Export failed","导出失败","書き出し失敗","내보내기 실패")).foregroundStyle(swAmber)}
                HStack(alignment:.top,spacing:14){
                    controls.frame(width:228)
                    VStack(spacing:14){plot;table}.frame(minWidth:470,maxWidth:.infinity)
                }
            }.font(.system(size:12)).monospacedDigit().foregroundStyle(swInk).tint(swTeal).padding(16).frame(width:max(748,geo.size.width))
        }}.background(Color(red:0.952,green:0.968,blue:0.977))
            .onAppear{ if base.isEmpty {load("ece");run()} }.onDisappear{stop()}
    }
}
private extension View{
    func swBox()->some View {
        self.padding(14).background(Color.white,in:RoundedRectangle(cornerRadius:12))
            .overlay(RoundedRectangle(cornerRadius:12).stroke(swBorder))
    }
}
