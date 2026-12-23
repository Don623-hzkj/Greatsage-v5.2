import SwiftUI
import Charts

private let controls:[String:(Double,Double,Double,Int)] = [
    "n0":(2,6,0.05,2),"power":(0.65,1.85,0.025,3),"te0":(0.5,5,0.05,2),"ti0":(0.5,6,0.05,2),
    "zeff":(1,4,0.05,2),"v0":(-150,150,5,0),"tsAngle":(60,150,1,0),"viewAngle":(0,65,1,0),
    "fvac":(0.5,2,0.05,2),"tau":(0.2,8,0.1,1),"reg":(0.1,5,0.1,1),"lowKeV":(0.2,4,0.1,1),
    "exposure":(10,500,10,0),"dFraction":(0.5,1,0.01,2),"noise":(0,3,0.1,1)]
private let thermal:[String:[String]]=["ts":["te0"],"ece":["te0"],"cxrs":["ti0","v0"],"bolo":["te0","zeff"],"neutron":["ti0"],"sxr":["te0","zeff"]]
private let instrumentKeys:[String:[String]]=["ts":["tsAngle"],"cxrs":["viewAngle"],"ece":["fvac","tau"],"bolo":["reg"],"neutron":["dFraction","exposure"],"sxr":["lowKeV","reg"]]

extension AppLanguage {
    func heading(_ id:String)->String{
        switch id{
        case "ts":return t("Thomson Scattering","汤姆孙散射","トムソン散乱","톰슨 산란")
        case "ece":return t("Electron Cyclotron Emission","电子回旋辐射","電子サイクロトロン放射","전자 사이클로트론 방출")
        case "cxrs":return t("Charge Exchange Spectroscopy","电荷交换光谱","荷電交換分光","전하 교환 분광")
        case "neutron":return t("Neutron Spectroscopy","中子能谱","中性子分光","중성자 분광")
        case "bolo":return t("Bolometry","辐射热计","ボロメータ","볼로미터")
        case "sxr":return t("Soft X-ray Imaging","软 X 射线成像","軟 X 線イメージング","연질 X선 영상")
        case "fleet":return t("Multi-Device Fleet","多装置仿真","多装置シミュレーション","다중 장치 시뮬레이션")
        case "invert":return t("Invert Everything","全诊断逆向","統合逆解析","통합 역해석")
        case "device":return t("MAST-U 3D","MAST-U 三维","MAST-U 3D","MAST-U 3D")
        case "scan":return t("Parameter Sweep","参数扫描","パラメータ走査","매개변수 스캔")
        case "joint":return t("Joint Inference","联合反演","統合推定","통합 추론")
        case "tomo":return t("Current Tomography","电流层析","電流トモグラフィ","전류 단층촬영")
        case "archive":return t("T1 Archive","T1 序列","T1 アーカイブ","T1 기록")
        default:return word(id)
        }
    }
    func limits(_ id:String)->String{
        switch id{
        case "ts":return t("Selden model · Temperature and density fits assume calibrated optics.","Selden 谱形模型 · 拟合温度和密度时假定光学系统已标定。","Selden モデル · 温度と密度の推定には校正済みの光学系を仮定します。","Selden 모델 · 온도와 밀도 추정 시 광학계가 보정되었다고 가정합니다.")
        case "ece":return t("X2 cutoff model · The field scan holds the equilibrium fixed. Blocked channels have no temperature estimate.","X2 截止模型 · 更改假设磁场时保持平衡不变。被截止的通道不估计温度。","X2 遮断モデル · 磁場走査中は平衡を固定し、遮断チャネルの温度は推定しません。","X2 차단 모델 · 자기장 스캔 중 평형은 고정되며 차단된 채널은 온도를 추정하지 않습니다.")
        case "cxrs":return t("Single C VI line · Thermal broadening and purely toroidal flow.","C VI 孤立谱线 · 由热展宽和线移推断温度与纯环向流速。","C VI 単線 · 熱広がりとトロイダル流のみを仮定します。","C VI 단일선 · 열적 선폭과 토로이달 흐름만 가정합니다.")
        case "neutron":return t("Thermal D–D neutron branch only. Assumed efficiency. No fast-ion or transport model.","只计算热 D–D 中子支路。探测效率为假设值，不含快离子或输运。","熱 D–D の中性子分岐のみ。効率は仮定値で高速イオンと輸送は含みません。","열 D–D 중성자 분기만 계산합니다. 효율은 가정값이며 고속 이온과 수송은 제외합니다.")
        default:return t("Optically thin bremsstrahlung · Four views, fixed boundary, no line radiation.","光学薄热轫致辐射 · 四组投影，固定边界，不含线辐射。","光学的に薄い制動放射 · 4 方向の投影、固定境界、線放射なし。","광학적으로 얇은 제동 복사 · 4방향 투영, 고정 경계, 선복사 제외.")
        }
    }
}

private struct NumberControl:View {
    @ObservedObject var studio:Studio
    let key:String
    @State private var entry=""
    @FocusState private var editing:Bool
    private var limits:(Double,Double,Double,Int){controls[key] ?? (0,4294967295,1,0)}
    private var value:Double{studio.params[key] ?? limits.0}
    func display(_ x:Double,_ digits:Int)->String {
        key=="seed" ? String(format:"%.0f",x):gsNumber(x,digits)
    }
    func commit(){
        let (lo,hi,step,d)=limits
        guard let x=Double(entry.replacingOccurrences(of:",",with:".")),x.isFinite,x>=lo,x<=hi,
              abs((x-lo)/step-((x-lo)/step).rounded())<1e-9 else {
            entry=display(value,d)
            studio.message=studio.t("Allowed range","允许范围","設定範囲","허용 범위")+"  "+display(lo,d)+" – "+display(hi,d)+"  ·  Δ "+gsNumber(step,d)
            return
        }
        let exact=Double(display(x,d)) ?? x
        studio.set(key,exact);entry=display(exact,d)
    }
    var body:some View {
        let (lo,hi,step,d)=limits
        VStack(spacing:3) {
            HStack(spacing:4){
                Text(key=="seed" ? studio.t("Random seed","随机种子","乱数シード","난수 시드"):studio.lang.word(key)).font(.system(size:12,weight:.medium)).lineLimit(1).minimumScaleFactor(0.8)
                Spacer(minLength:2)
                TextField("",text:$entry).focused($editing).multilineTextAlignment(.trailing)
                    .textFieldStyle(.roundedBorder).monospacedDigit().font(.system(size:12,weight:.semibold)).frame(width:key=="seed" ? 110:59)
                    .onSubmit{editing=false}.onChange(of:editing){_,on in if !on{commit()}}
                    .onChange(of:value,initial:true){_,x in if !editing{entry=display(x,d)}}
                if let u=swUnits[key]{Text(u).font(.system(size:10)).foregroundStyle(gsMuted)}
            }
            if key != "seed" {
                Slider(value:Binding(get:{value},set:{x in
                    let rounded=Double(gsNumber(max(lo,min(hi,x)),d)) ?? value
                    studio.set(key,rounded)
                }),in:lo...hi,step:step).controlSize(.small).tint(gsAccent)
                    .accessibilityLabel(studio.lang.word(key))
            }
        }
    }
}
private struct Inspector:View {
    @ObservedObject var studio:Studio
    var id:String {studio.instrument}
    var t:(String,String,String,String)->String{studio.lang.t}
    func label(_ s:String)->some View{Text(s).font(.system(size:11,weight:.semibold)).foregroundStyle(gsMuted).tracking(0.5)}
    var body:some View{
        ScrollView {
            VStack(alignment:.leading,spacing:14){
                HStack{
                    Label(t("Inspector","工况参数","条件設定","조건 설정"),systemImage:"slider.horizontal.3").font(.system(size:14,weight:.semibold))
                    Spacer()
                    Button {studio.apply(id,studio.defaults)} label:{Image(systemName:"arrow.counterclockwise")}.buttonStyle(.borderless).help(t("Reset","恢复示例","初期化","초기화"))
                }
                Divider()
                label(t("PLASMA","等离子体","プラズマ","플라스마"))
                HStack{
                    Text(t("Current","平衡电流","平衡電流","평형 전류"))
                    Spacer()
                    Picker("",selection:Binding(get:{studio.params["ip"]!},set:{studio.set("ip",$0)})){
                        ForEach([570.0,585,600,607.5,615,630],id:\.self){v in Text(gsNumber(v,v==607.5 ? 1:0)+" kA").tag(v)}
                    }.labelsHidden().frame(width:112)
                }
                ForEach(["n0","power"]+(thermal[id] ?? []),id:\.self){k in NumberControl(studio:studio,key:k)}
                Divider()
                label(t("INSTRUMENT","测量设置","計測設定","측정 설정"))
                if ["ts","cxrs"].contains(id){
                    HStack{
                        Text(t("Sample R","测点 R","測定点 R","측정점 R"))
                        Spacer()
                        Picker("",selection:Binding(get:{Int(studio.params["point"]!)},set:{studio.set("point",Double($0))})){
                            ForEach(0..<6,id:\.self){j in Text(gsNumber((studio.lib["points"] as! [Double])[j])+" m").tag(j)}
                        }.labelsHidden().frame(width:112)
                    }
                }
                ForEach((instrumentKeys[id] ?? [])+["noise","seed"],id:\.self){k in NumberControl(studio:studio,key:k)}
                Button {studio.set("seed",Double(UInt32(studio.params["seed"] ?? 42) &+ 0x9e3779b9))} label:{
                    Label(t("Resample noise","重新采样噪声","ノイズ再生成","잡음 다시 생성"),systemImage:"shuffle").frame(maxWidth:.infinity)
                }.controlSize(.large)
                if id=="ece"{
                    let f=studio.params["fvac"] == 0.5 ? 1.8:0.5
                    Button {studio.set("fvac",f)} label:{Text("F → "+gsNumber(f,1)+" T·m").frame(maxWidth:.infinity)}
                }
                Divider()
                Text(studio.lang.limits(id)).foregroundStyle(gsMuted).font(.system(size:11.5)).lineSpacing(3).fixedSize(horizontal:false,vertical:true)
            }.padding(16)
        }.frame(width:244).background(Color.white)
    }
}
struct Diagnostics:View {
    @ObservedObject var studio:Studio
    var id:String {studio.instrument}
    var lang:AppLanguage {studio.lang}
    var t:(String,String,String,String)->String{lang.t}
    var data:GSData{studio.result}
    var spectra:[GSData]{data["spectra"] as? [GSData] ?? []}
    var modelInfo:String{
        let r=gsNumber(data["R_m"] as? Double ?? 0)
        switch id {
        case "ts":return "TS    /    1064 nm    /    R = "+r+" m"
        case "ece":return "ECE    /    X2    /    F = "+gsNumber(studio.params["fvac"]!,2)+" T·m"
        case "cxrs":return "CXRS    /    C VI   529.06 nm    /    R = "+r+" m"
        case "sxr":return "SXR    /    "+gsNumber(studio.params["lowKeV"]!,1)+" – 10 keV"
        case "bolo":return "0°   /   45°   /   90°   /   135°"
        default:return "D(d,n)³He    /    2.45 MeV"
        }
    }
    func metric(_ m:GSData, index:Int)->some View {
        let label=m["label"] as? String ?? ""
        let x=m["value"] as? Double ?? .nan
        let precision=m["digits"] as? Int ?? 2
        let unit=m["unit"] as? String ?? ""
        let old=(studio.refResult?["metrics"] as? [GSData])?.first{$0["label"] as? String==label}?["value"] as? Double
        return VStack(alignment:.leading,spacing:6){
            Text(lang.word(label)).font(.system(size:12,weight:.medium)).foregroundStyle(gsMuted)
            HStack(alignment:.firstTextBaseline,spacing:4){
                Text(gsNumber(x,precision)).font(.system(size:23,weight:.semibold,design:.rounded))
                    .foregroundStyle(index%2==0 ? gsAccent:gsInk)
                if unit != "个"{Text(unit).font(.system(size:11)).foregroundStyle(gsMuted)}
            }
            if let o=old {Text("Δ  "+(x>o ? "+":"")+gsNumber(x-o,precision)).font(.system(size:11,weight:.medium)).foregroundStyle(gsViolet)}
        }.monospacedDigit().frame(maxWidth:.infinity,alignment:.leading).minimumScaleFactor(0.65).lineLimit(1)
    }
    var banner:String?{
        guard !(data["warning"] as? String ?? "").isEmpty else{return nil}
        if id=="ece"{
            let blocked=(data["accessible"] as? [Bool] ?? []).filter{!$0}.count
            let what = blocked>0 ? String(blocked)+t(" channels blocked. "," 个通道被截止。"," チャネルが遮断。","개 채널 차단됨. "):""
            return what + (studio.params["fvac"]==0.5 ? t("Only visible channels are fitted.","仅反演可达通道。","可視域のみ推定。","가시 채널만 추정합니다."):t("Hypothetical field, equilibrium unchanged.","假设磁场，平衡保持不变。","仮想磁場、平衡は固定。","가상 자기장, 평형 고정."))
        }
        if id=="neutron"{return t("Low counts or unresolved width. Increase exposure.","计数不足或热展宽未分辨，请延长积分时间。","計数不足または熱幅未分解。積分時間を延長してください。","계수 부족 또는 선폭 미분해. 노출을 늘리세요.")}
        return t("Check fit limits and signal quality before interpreting.","请检查拟合边界和信号质量。","推定範囲と信号品質を確認してください。","추정 범위와 신호 품질을 확인하세요.")
    }
    @ViewBuilder var detail:some View {
        if !spectra.isEmpty {
            VStack(alignment:.leading,spacing:12){
                HStack {
                    Text(t("Midplane samples","中平面测点","赤道面の測定点","중앙면 측정점")).font(.headline)
                    Spacer()
                    if id=="ts"{
                        Button{studio.transfer()}label:{Label(t("Joint inference","送入联合反演","統合推定へ","통합 추론으로"),systemImage:"arrow.right.circle.fill")}.buttonStyle(.borderless)
                    }
                }
                HStack(spacing:6){
                    ForEach(0..<spectra.count,id:\.self){j in
                        let p=spectra[j]["params"] as? GSData ?? [:]
                        let isTS=id=="ts"
                        let picked=j==Int(studio.params["point"]!)
                        Button{studio.set("point",Double(j))}label:{
                            VStack(spacing:5){
                                Text("R "+gsNumber(spectra[j]["R_m"] as? Double ?? .nan)+" m").font(.caption)
                                Text(gsNumber(p[isTS ? "te_keV":"ti_keV"] as? Double ?? .nan)+" keV").font(.system(size:14,weight:.semibold,design:.rounded))
                                Text(gsNumber(p[isTS ? "ne_1e19_m3":"velocity_km_s"] as? Double ?? .nan,isTS ? 2:1)+(isTS ? " ×10¹⁹ m⁻³":" km/s")).font(.system(size:10))
                            }.frame(maxWidth:.infinity).padding(.vertical,9).lineLimit(1).minimumScaleFactor(0.62)
                                .foregroundStyle(picked ? Color.white:gsInk)
                                .background(picked ? gsAccent:gsPaper,in:RoundedRectangle(cornerRadius:6))
                        }.buttonStyle(.plain)
                    }
                }
            }.gsCard()
        }else if let p=data["profile"] as? GSData,let x=p["x"] as? [Double],let truth=p["truth"] as? [Double],let fitted=p["fit"] as? [Any] {
            VStack(alignment:.leading){
                Text(t("Midplane electron temperature","中平面电子温度","赤道面電子温度","중앙면 전자 온도")+" · keV").font(.headline)
                Chart(x.indices,id:\.self){j in
                    LineMark(x:.value("R",x[j]),y:.value("Tₑ",truth[j])).foregroundStyle(Color.orange).lineStyle(StrokeStyle(lineWidth:1.6,dash:[5,4]))
                    if let v=fitted[j] as? Double { PointMark(x:.value("R",x[j]),y:.value("Tₑ",v)).foregroundStyle(gsAccent)}
                }.chartXAxisLabel("R / m").frame(height:135)
                Text(t("Orange · input     Teal · estimates","橙线为输入，绿点为反演","橙線は入力、緑点は推定","주황색 입력 · 청록색 추정")).font(.caption).foregroundStyle(gsMuted)
            }.gsCard()
        }
    }
    @ViewBuilder var table:some View{
        if let xs=data["x"] as? [Double]{
            let cols=["truth","observed","sigma","fit"].map{data[$0] as? [Double] ?? []}
            let title = ["ts":"nm","cxrs":"nm","ece":"GHz","neutron":"keV"][id] ?? "#"
            DisclosureGroup(t("Channel data","通道数据","チャネルデータ","채널 데이터")){
                VStack {
                    HStack {ForEach([title,t("Noiseless","无噪声","ノイズなし","잡음 없음"),t("Reading","观测","観測","관측"),"σ",t("Fit","拟合","推定","추정")],id:\.self){v in Text(v).frame(maxWidth:.infinity,alignment:.trailing)}}
                    ScrollView {LazyVStack{ForEach(xs.indices,id:\.self){j in
                        HStack{
                            Text(gsNumber(xs[j],3)).frame(maxWidth:.infinity,alignment:.trailing)
                            ForEach(0..<4,id:\.self){k in Text(cols[k].indices.contains(j) ? String(format:"%.5g",cols[k][j]):"—").frame(maxWidth:.infinity,alignment:.trailing)}
                        }.font(.system(size:11,design:.monospaced)).padding(.vertical,3).background(j%2==0 ? gsPaper:.clear)
                    }}}.frame(height:240)
                }.padding(.top,10)
            }.gsCard()
        }
    }
    var body:some View{
        HStack(spacing:0){
            ScrollView {
                VStack(alignment:.leading,spacing:13){
                    HStack{
                        VStack(alignment:.leading,spacing:5){
                            Text(lang.heading(id)).font(.system(size:23,weight:.bold))
                            Text(modelInfo).font(.system(size:12,weight:.medium)).foregroundStyle(gsMuted)
                        }
                        Spacer()
                        Button {studio.toggleReference()}label:{
                            Label(studio.reference==nil ? t("Pin baseline","固定对照","基準を固定","기준 고정"):t("Unpin","取消对照","固定解除","기준 해제"),systemImage:studio.reference==nil ? "pin":"pin.slash")
                        }
                    }
                    if let base=studio.reference{
                        let delta=base.keys.sorted().filter{base[$0] != studio.params[$0]}.map{key in key+" "+String(format:"%.4g",base[key]!)+" → "+String(format:"%.4g",studio.params[key]!)}.joined(separator:"    ")
                        HStack{
                            Image(systemName:"pin.fill")
                            Text(delta.isEmpty ? t("Baseline pinned. Adjust a parameter.","已固定对照，请调节参数。","基準を固定しました。パラメータを変更してください。","기준을 고정했습니다. 값을 조정하세요."):delta).font(.caption)
                            Spacer();Button(t("Restore","还原","復元","복원")){studio.params=base;studio.compute()}.buttonStyle(.borderless)
                        }.foregroundStyle(gsViolet).padding(10).background(gsViolet.opacity(0.08),in:RoundedRectangle(cornerRadius:6))
                    }
                    if let metrics=data["metrics"] as? [GSData] {
                        HStack(spacing:14){ForEach(metrics.indices,id:\.self){j in
                            if j>0{Divider()}
                            metric(metrics[j],index:j)
                        }}.fixedSize(horizontal:false,vertical:true).gsCard(14)
                        if let warning=banner{Label(warning,systemImage:"exclamationmark.triangle").font(.callout).foregroundStyle(Color(red:0.6,green:0.29,blue:0.06)).padding(10).frame(maxWidth:.infinity,alignment:.leading).background(Color.orange.opacity(0.10),in:RoundedRectangle(cornerRadius:6))}
                        HStack(spacing:12){
                            SignalPlot(lang:lang,id:id,result:data,baseline:studio.refResult,channel:$studio.channel)
                                .frame(maxWidth:.infinity).frame(height:322).gsCard(12)
                            PlasmaMap(lang:lang,id:id,lib:studio.lib,result:data,params:studio.params,channel:studio.channel){j in studio.set("point",Double(j))}
                                .frame(width:["bolo","sxr"].contains(id) ? 292:201,height:346)
                        }.id(id)
                        detail
                        table
                    }else if studio.working{ProgressView().frame(maxWidth:.infinity,minHeight:240)}
                }.padding(17).opacity(studio.working ? 0.58:1).disabled(studio.working)
            }
            Divider()
            Inspector(studio:studio)
        }.foregroundStyle(gsInk)
    }
}
