import AppKit
import UniformTypeIdentifiers

// Two-page vector PDF. All results are calculated afresh from the numeric snapshots.
@MainActor
func saveNativeReport(lang:AppLanguage, lab:NativeEngine, id:String, params:[String:Double], baseline:[String:Double]?, name:String) throws {
    let panel=NSSavePanel()
    panel.allowedContentTypes=[.pdf]
    panel.nameFieldStringValue="Greatsage-\(id).pdf"
    panel.title=lang.t("Save experiment report","保存实验报告","実験レポートを保存","실험 보고서 저장")
    guard panel.runModal() == .OK,let url=panel.url else {return}
    let data=try nativeReportData(lang:lang,lab:lab,id:id,params:params,baseline:baseline,name:name)
    try data.write(to:url,options:.atomic)
}

@MainActor
func nativeReportData(lang:AppLanguage, lab:NativeEngine, id:String, params:[String:Double], baseline:[String:Double]?, name:String) throws -> Data {
    let t=lang.t
    let signal=try lab.call("signal",["id":id,"params":params])
    func results(_ settings:[String:Double]) throws -> [String:[String:Any]] {
        var result=[String:[String:Any]]()
        for key in swIDs {result[key]=try lab.call("metrics",["id":key,"params":settings])}
        return result
    }
    let current=try results(params), ref=try baseline.map(results)
    let buffer=NSMutableData()
    var page=CGRect(x:0,y:0,width:595.276,height:841.89)
    guard let consumer=CGDataConsumer(data:buffer as CFMutableData),
          let pdf=CGContext(consumer:consumer,mediaBox:&page,nil) else {throw CocoaError(.fileWriteUnknown)}
    let ink=NSColor(srgbRed:0.07,green:0.18,blue:0.26,alpha:1)
    let teal=NSColor(srgbRed:0,green:0.45,blue:0.42,alpha:1)
    let pale=NSColor(srgbRed:0.93,green:0.97,blue:0.97,alpha:1)
    let gray=NSColor(srgbRed:0.27,green:0.37,blue:0.45,alpha:1)
    let line=NSColor(srgbRed:0.83,green:0.88,blue:0.9,alpha:1)
    let rust=NSColor(srgbRed:0.68,green:0.32,blue:0.06,alpha:1)
    let time=ISO8601DateFormatter().string(from:Date())
    let fingerprint=lab.bundle["fingerprint"] as? String ?? "—"
    func txt(_ text:String,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ size:CGFloat=10,_ color:NSColor?=nil,_ bold:Bool=false,_ h:CGFloat=16,_ right:Bool=false) {
        let p=NSMutableParagraphStyle()
        p.alignment=right ? .right : .left
        p.lineBreakMode=h>=size*2.5 ? .byWordWrapping : .byTruncatingTail
        let a:[NSAttributedString.Key:Any]=[.font:NSFont.systemFont(ofSize:size,weight:bold ? .semibold:.regular),.foregroundColor:color ?? ink,.paragraphStyle:p]
        (text as NSString).draw(with:CGRect(x:x,y:y,width:w,height:h),options:[.usesLineFragmentOrigin,.truncatesLastVisibleLine],attributes:a)
    }
    func box(_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ h:CGFloat,_ color:NSColor){
        pdf.setFillColor(color.cgColor);pdf.fill(CGRect(x:x,y:y,width:w,height:h))
    }
    let logo = Bundle.main.url(forResource:"Mark",withExtension:"png").flatMap{NSImage(contentsOf:$0)}
    func begin(_ title:String){
        pdf.beginPDFPage(nil);pdf.saveGState()
        pdf.translateBy(x:0,y:page.height);pdf.scaleBy(x:1,y:-1)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current=NSGraphicsContext(cgContext:pdf,flipped:true)
        box(0,0,596,70,ink);box(0,70,596,3,teal)
        logo?.draw(in:NSRect(x:34,y:12,width:46,height:46),from:.zero,operation:.sourceOver,fraction:1,respectFlipped:true,hints:nil)
        let left:CGFloat=logo==nil ? 34:91
        txt("Greatsage",left,11,130,21,.white,true,28)
        txt("核衷科技  ·  NucZ-Tec",left+1,42,130,10,.white)
        txt(title,225,18,335,14,.white,true,21,true)
        txt(time,300,43,260,9,.white,false,14,true)
    }
    func finish(_ number:Int){
        box(34,792,527,0.7,line)
        txt(t("Synthetic study  ·  Not validated on experimental discharges","合成研究数据  ·  尚未用实验放电验证","合成データ  ·  実放電による検証は未実施","합성 데이터  ·  실제 방전으로 검증되지 않음"),34,801,444,9,gray)
        txt("\(number)  /  2",490,801,71,9,teal,true,15,true)
        NSGraphicsContext.restoreGraphicsState()
        pdf.restoreGState();pdf.endPDFPage()
    }
    func word(_ key:String)->String {
        let a=swNames[key]?.components(separatedBy:"|") ?? []
        return a.count==4 ? t(a[0],a[1],a[2],a[3]) : key
    }
    func num(_ x:Double?)->String {
        guard let x,x.isFinite else{return "—"}
        return String(format:"%.5g",x)
    }
    func metric(_ data:[String:Any]?,_ key:String)->String {
        let list=data?["metrics"] as? [[String:Any]] ?? []
        guard let item=list.first(where:{$0["label"] as? String==key}), let v=item["value"] as? Double,v.isFinite else{return "—"}
        let u=swUnits[key] ?? (key=="可反演通道" ? item["unit"] as? String ?? "" : "")
        return num(v)+" "+u
    }
    begin(t("Synthetic diagnostic report","合成诊断实验报告","合成診断レポート","합성 진단 보고서"))
    txt(name.isEmpty ? word(id) : name,34,89,527,18,ink,true,26)
    txt(word(id)+"   ·   MAST-U-like   ·   "+num(params["ip"])+" kA",34,119,520,11,teal,true)
    let xs=signal["x"] as? [Double] ?? []
    let obs=signal["observed"] as? [Double] ?? [], fit=signal["fit"] as? [Double] ?? [], truth=signal["truth"] as? [Double] ?? []
    let axes:[String:(String,String)]=[
        "ts":("λ / nm","e⁻ / pixel"),"cxrs":("λ / nm","e⁻ / pixel"),"ece":("f / GHz","Tᵦ / keV"),
        "neutron":("E / keV",t("Counts / bin","计数 / 能道","カウント / ビン","계수 / 채널")),
        "sxr":(t("Sightline","视线编号","視線番号","시선 번호"),"W m⁻² sr⁻¹"),"bolo":(t("Sightline","视线编号","視線番号","시선 번호"),"W m⁻² sr⁻¹")]
    let labels=axes[id] ?? ("x","y")
    txt(labels.1,34,148,158,9,gray)
    let legends=[t("Observed","合成观测","観測値","관측"),t("Fitted","拟合","推定","추정"),t("Noiseless","无噪声","ノイズなし","무잡음")]
    for i in 0..<3 {
        let x=CGFloat(302+i*90),color=[ink,teal,rust][i]
        box(x,154,12,2,color);txt(legends[i],x+16,148,68,9,color)
    }
    let numbers=(obs+fit+truth).filter(\.isFinite)
    if let xmin=xs.min(),let xmax=xs.max(),xmin<xmax,!numbers.isEmpty {
        let lo=min(0,numbers.min() ?? 0),hi=max(1e-15,numbers.max() ?? 1)
        func x(_ v:Double)->CGFloat { 92+451*(v-xmin)/(xmax-xmin) }
        func y(_ v:Double)->CGFloat { 337-157*(v-lo)/(hi-lo) }
        for i in 0...4 {
            let v=lo+Double(i)*(hi-lo)/4
            box(92,y(v),451,0.6,line);txt(num(v),28,y(v)-6,57,9,gray,false,15,true)
        }
        for i in 0...5 {
            let v=xs[Int((Double(i*(xs.count-1))/5).rounded())]
            txt(num(v),x(v)-22,346,44,9,gray)
        }
        txt(labels.0,264,365,185,9,gray)
        let dirs=(signal["channels"] as? [[String:Any]] ?? []).map{$0["normal_deg"] as? Double}
        func curve(_ values:[Double],_ color:NSColor,_ dash:[CGFloat]){
            pdf.setStrokeColor(color.cgColor);pdf.setLineWidth(1.4);pdf.setLineDash(phase:0,lengths:dash)
            var prev=false
            for (i,value) in values.prefix(xs.count).enumerated(){
                guard value.isFinite,xs[i].isFinite else {prev=false;continue}
                let p=CGPoint(x:x(xs[i]),y:y(value))
                if prev && (dirs.count != xs.count || dirs[i]==dirs[i-1]) {pdf.addLine(to:p)} else {pdf.move(to:p)}
                prev=true
            }
            pdf.strokePath()
        }
        curve(fit,teal,[]);curve(truth,rust,[3,3])
        pdf.setFillColor(ink.cgColor)
        for (i,v) in obs.prefix(xs.count).enumerated() where xs[i].isFinite && v.isFinite {
            pdf.fillEllipse(in:CGRect(x:x(xs[i])-1,y:y(v)-1,width:2,height:2))
        }
    }else{txt(t("Signal unavailable","无可用信号","信号なし","신호 없음"),200,245,225,12,rust)}
    txt(t("Six diagnostics","六类诊断概览","6 つの診断","6개 진단"),34,397,425,14,ink,true,21)
    box(34,427,527,24,pale)
    let heads=[t("Diagnostic","诊断","診断","진단"),t("Metric","指标","指標","지표"),t("Current","当前","現在","현재"),t("Reference","对照","基準","기준")]
    for (i,x) in [42,163,322,451].enumerated() where i<3 || ref != nil {txt(heads[i],CGFloat(x),432,109,10,teal,true)}
    let summary=["ts":["拟合 Tₑ","拟合 nₑ"],"ece":["可反演通道","可见区 Tₑ 均方根误差"],"cxrs":["拟合旋转速度","拟合 Tᵢ"],
                 "neutron":["计数反推源强","谱宽反演 Tᵢ"],"bolo":["重建功率","图像相对误差"],"sxr":["重建功率","图像相对误差"]]
    for (i,k) in swIDs.enumerated(){
        let y=CGFloat(451+i*44)
        if k==id {box(34,y,527,44,pale)}
        txt(word(k),42,y+11,119,10,ink,true,28)
        let flagged=[current[k],ref?[k]].contains { !(($0?["warning"] as? String) ?? "").isEmpty }
        if flagged {box(34,y+5,3,32,rust)}
        for (j,key) in (summary[k] ?? []).enumerated(){
            let top=y+6+CGFloat(j*16)
            txt(word(key),163,top,155,9.5,gray)
            txt(metric(current[k],key),322,top,126,9.5,ink,true)
            if let ref {txt(metric(ref[k],key),451,top,109,9.5,gray)}
        }
        box(34,y+43,527,0.5,line)
    }
    txt(t("Amber marks a model warning in either run. A dash indicates an unavailable estimate. Local spectra use each run’s selected radius.","橙色竖线标出任一组含模型提示的诊断。横线表示无法估计。局域光谱按各组所选半径计算。","橙色は一方にモデル上の注意があることを示します。横線は推定不可。局所スペクトルは各実験の測定点を使用。","주황색은 모델 경고, 대시는 추정 불가를 뜻합니다. 각 실험의 선택 반경에서 국소 스펙트럼을 계산합니다."),34,733,527,10,gray,false,46)
    finish(1)
    begin(t("Inputs and model limits","输入与模型边界","入力とモデルの限界","입력 및 모델 한계"))
    let extras=["ip":t("Plasma current","等离子体电流","プラズマ電流","플라즈마 전류"),
                "point":t("Sample radius R","测点半径 R","測定半径 R","측정 반경 R"),
                "seed":t("Random seed","随机种子","乱数シード","난수 시드")]
    let keys=["ip","n0","power","te0","ti0","zeff","v0","point","tsAngle","viewAngle","fvac","tau","reg","lowKeV","exposure","dFraction","noise","seed"]
    func read(_ key:String,_ p:[String:Double])->String {
        guard let value=p[key],value.isFinite else{return "—"}
        if key=="point" {
            let points=[0.53,0.65,0.85,1.01,1.17,1.29]
            guard let idx=Int(exactly:value),points.indices.contains(idx) else{return "—"}
            return num(points[idx])+" m"
        }
        return key=="seed" ? String(format:"%.0f",value) : num(value)+" "+(key=="ip" ? "kA":swUnits[key] ?? "")
    }
    box(34,94,527,24,pale)
    txt(t("Parameter","输入量","入力","입력값"),42,100,252,10,teal,true)
    txt(heads[2],322,100,127,10,teal,true)
    if baseline != nil {txt(heads[3],451,100,108,10,teal,true)}
    for (i,k) in keys.enumerated(){
        let y=CGFloat(118+22*i)
        if let baseline,params[k] != baseline[k] {box(34,y,527,22,pale);box(34,y,2,22,teal)}
        txt(extras[k] ?? word(k),42,y+4,259)
        txt(read(k,params),322,y+4,127,10,ink,true)
        if let baseline {txt(read(k,baseline),451,y+4,108,10,gray)}
        box(34,y+21,527,0.4,line)
    }
    txt(t("Model limits","适用范围","適用範囲","적용 범위"),34,532,500,13,ink,true,21)
    let limits=[
        t("FreeGSNKE equilibrium is fixed. Density, temperature and flow profiles are prescribed. ECE field changes retune the receiver without a new equilibrium.","使用固定的 FreeGSNKE 磁平衡。密度、温度和流速剖面由输入给定。ECE 改变磁场会重设接收通带，未重新求解平衡。","FreeGSNKE の磁気平衡を固定し、密度、温度、流速分布は入力から設定します。ECE 磁場の変更時に平衡は再計算しません。","FreeGSNKE 고정 평형에 밀도·온도·유속을 지정합니다. ECE 자기장을 바꿔도 평형을 다시 계산하지 않습니다."),
        t("TS assumes noncollective scattering. CXRS uses one carbon line. ECE excludes cutoff channels from the temperature inversion.","汤姆孙模型采用非集体散射，电荷交换光谱采用单一碳谱线。电子回旋辐射温度反演排除截止通道。","非集団トムソン散乱と炭素単線の荷電交換分光を仮定し、ECE 温度推定から遮断されたチャネルを除外します。","비집단 톰슨 산란과 탄소 단일선을 사용하며 ECE 온도 추정에서 차단된 채널을 제외합니다."),
        t("Bolometer and soft X-ray images model thermal bremsstrahlung only. Neutron spectra are thermal D-D estimates. Few counts can leave the thermal width unresolved.","辐射热计与软 X 射线仅模拟热轫致辐射。中子能谱使用热 D-D 模型，低计数下可能无法分辨热展宽。","放射像は熱制動放射のみ。中性子は熱 D-D 反応を仮定し、計数が少ないと熱幅が推定できません。","복사 영상은 열 제동복사만 포함합니다. 열 D-D 중성자 모델에서 계수가 낮으면 열적 폭을 구분하기 어렵습니다。")]
    for (j,note) in limits.enumerated(){txt(note,34,561+CGFloat(j*48),526,10,gray,false,46)}
    txt(t("Model and data","模型与数据","モデルとデータ","모델 및 데이터")+"  ·  SHA-256",34,720,520,10,teal,true)
    txt(fingerprint,34,742,520,9,gray,false,39)
    finish(2)
    pdf.closePDF()
    return buffer as Data
}
