import SwiftUI

private let spNavy=Color(red:0.08,green:0.19,blue:0.28)
private let spGray=Color(red:0.31,green:0.4,blue:0.48)
private let spTeal=Color(red:0.0,green:0.47,blue:0.44)
private let spBlue=Color(red:0.18,green:0.39,blue:0.69)
private let spOrange=Color(red:0.76,green:0.35,blue:0.08)
private let spPurple=Color(red:0.53,green:0.29,blue:0.72)
private func spNumber(_ n:Double?,_ digits:Int=5)->String {
    guard let v=n,v.isFinite else{return "—"}
    return v == 0 ? "0" : String(format:"%.*g",digits,v)
}

private struct SPSeries {
    let xs,observed,fit,truth,sigma:[Double]
    let visible:[Bool]
    let angles,offsets:[Double]
    let label:String
    let bin:Double?
    let isFiltered:Bool
    init?(_ data:[String:Any]){
        guard let x=data["x"] as? [Double],x.count>1,x.allSatisfy(\.isFinite),
              zip(x,x.dropFirst()).allSatisfy({$0<$1}) else{return nil}
        xs=x
        func nums(_ key:String)->[Double] {
            let a=data[key] as? [Any] ?? []
            return x.indices.map{ $0<a.count ? a[$0] as? Double ?? .nan : .nan }
        }
        fit=nums("fit");observed=nums("observed");truth=nums("truth");sigma=nums("sigma")
        let a=data["accessible"] as? [Bool] ?? []
        visible=a.count==x.count ? a:[]
        let ch=data["channels"] as? [[String:Any]] ?? []
        angles=ch.compactMap{$0["normal_deg"] as? Double}
        offsets=ch.compactMap{$0["offset_m"] as? Double}
        label=(data["xlabel"] as? String ?? "")+"|"+(data["ylabel"] as? String ?? "")
        bin=(data["calibration"] as? [String:Any])?["binWidth_keV"] as? Double
        isFiltered=data["band_keV"] is [Any]
    }
    func compatible(_ b:SPSeries,id:String)->Bool {
        guard label==b.label,b.fit.contains(where:\.isFinite),isFiltered==b.isFiltered else{return false}
        switch id {
        case "bolo","sxr":
            return xs==b.xs && angles.count==xs.count && angles==b.angles && offsets.count==xs.count &&
                offsets.count==b.offsets.count && zip(offsets,b.offsets).allSatisfy{abs($0-$1)<1e-8}
        case "neutron":return bin != nil && bin==b.bin
        case "ece":return true // Each reception band is plotted at its own physical frequency.
        default:return xs==b.xs
        }
    }
    func starts(_ i:Int)->Bool {
        i==0 || (angles.count==xs.count && angles[i] != angles[i-1])
    }
}

private struct SPGrid {
    let s:SPSeries,ref:SPSeries?
    let indices:ClosedRange<Int>
    let x0,x1,y0,y1,step:Double
    let band:Bool
    init(_ source:SPSeries,_ base:SPSeries?,_ zoom:ClosedRange<Int>?,_ showSD:Bool){
        s=source;ref=base;band=showSD
        let n=source.xs.count
        let range=zoom.flatMap { $0.lowerBound>=0 && $0.upperBound<n && $0.count>=3 ? $0:nil }
        let indices=range ?? 0...(n-1)
        self.indices=indices
        let left=source.xs[indices.lowerBound],right=source.xs[indices.upperBound]
        let minX=range==nil ? min(left,base?.xs.first ?? left):left
        let maxX=range==nil ? max(right,base?.xs.last ?? right):right
        x0=minX;x1=maxX
        var low=Double.infinity,high = -Double.infinity
        func include(_ val:Double){if val.isFinite {low=min(low,val);high=max(high,val)}}
        for j in indices {
            include(source.truth[j]); include(source.observed[j]);include(source.fit[j])
            if showSD {include(source.truth[j]+source.sigma[j]);include(source.truth[j]-source.sigma[j])}
        }
        if let b=base{for j in b.xs.indices where (minX...maxX).contains(b.xs[j]){include(b.fit[j])}}
        if !low.isFinite{low=0;high=1}
        if range==nil {low=min(0,low)}
        let span=high==low ? max(abs(high)*0.1,0.01) : high-low
        if high==low {low -= span*0.5; high += span*0.5}
        let unit=pow(10.0,floor(log10(span/4)))
        step=unit*([1.0,1.5,2,2.5,3,4,5,6,8,10].first{$0*unit>=span/5.4} ?? 10)
        y0=low-span*0.05;y1=high+span*0.07
    }
    func bounds(_ size:CGSize)->CGRect {
        let margin:CGFloat=size.width<380 ? 52:64
        return CGRect(x:margin,y:s.angles.isEmpty ? 8:19,width:max(1,size.width-margin-12),
                      height:max(1,size.height-(s.angles.isEmpty ? 32:43)))
    }
    func x(_ value:Double,_ box:CGRect)->CGFloat {box.minX+box.width*(value-x0)/(x1-x0)}
    func y(_ value:Double,_ box:CGRect)->CGFloat {box.maxY-box.height*(value-y0)/(y1-y0)}
    func near(_ value:CGFloat,_ size:CGSize)->Int{
        let box=bounds(size)
        let target=x0+(x1-x0)*(value-box.minX)/box.width
        return indices.min(by:{abs(s.xs[$0]-target)<abs(s.xs[$1]-target)}) ?? indices.lowerBound
    }
    func draw(_ ctx:inout GraphicsContext,_ size:CGSize,_ selected:Int,_ drag:ClosedRange<Int>?){
        let box=bounds(size)
        let thin=Color(red:0.865,green:0.9,blue:0.93)
        func label(_ value:String,_ a:CGFloat,_ b:CGFloat,_ anchor:UnitPoint = .center){
            ctx.draw(Text(value).font(.system(size:10.5).monospacedDigit()).foregroundColor(spGray),at:CGPoint(x:a,y:b),anchor:anchor)
        }
        func line(_ a:CGFloat,_ b:CGFloat,_ c:CGFloat,_ d:CGFloat,_ color:Color,_ dash:[CGFloat]=[]){
            var path=Path();path.move(to:CGPoint(x:a,y:b));path.addLine(to:CGPoint(x:c,y:d))
            ctx.stroke(path,with:.color(color),style:StrokeStyle(lineWidth:0.85,dash:dash))
        }
        for i in indices where !s.visible.isEmpty && !s.visible[i]{
            let left=i==0 ? s.xs[i]:(s.xs[i]+s.xs[i-1])/2
            let right=i==s.xs.count-1 ? s.xs[i]:(s.xs[i]+s.xs[i+1])/2
            let shade=CGRect(x:x(left,box),y:box.minY,width:x(right,box)-x(left,box),height:box.height)
            ctx.fill(Path(shade.intersection(box)),with:.color(spOrange.opacity(0.075)))
        }
        for j in 0..<10 {
            let v=(ceil(y0/step)+Double(j))*step
            if v>y1 {break}
            let t=y(v,box)
            line(box.minX,t,box.maxX,t,thin)
            label(spNumber(v,3),box.minX-5,t,.trailing)
        }
        let ticks=max(2,min(6,indices.count-1,Int(box.width/76)))
        for j in 0...ticks {
            let xVal=x0+(x1-x0)*Double(j)/Double(ticks)
            let a=s.angles.isEmpty ? xVal : xVal.rounded(), b=x(a,box)
            if a<x0 || a>x1 {continue}
            line(b,box.minY,b,box.maxY,thin.opacity(0.8),[2,4])
            label(spNumber(a,6),b,box.maxY+13,j==0 ? .leading:j==ticks ? .trailing:.center)
        }
        if s.angles.count==s.xs.count {
            for j in indices where s.starts(j) || j==indices.lowerBound {
                let u=x(s.xs[j],box)
                if u<box.maxX-24 {label(spNumber(s.angles[j])+"°",u,8,.leading)}
                line(u,box.minY,u,box.maxY,spGray.opacity(0.55),[3,4])
            }
        }
        ctx.clip(to:Path(box.insetBy(dx:-4,dy:-4)))
        if band {
            var upper=[CGPoint](),lower=[CGPoint]()
            func shade(){
                guard !upper.isEmpty else{return}
                var path=Path()
                path.addLines(upper+lower.reversed());path.closeSubpath()
                ctx.fill(path,with:.color(spTeal.opacity(0.16)))
                upper.removeAll(keepingCapacity:true);lower.removeAll(keepingCapacity:true)
            }
            for j in indices {
                if s.starts(j){shade()}
                guard s.truth[j].isFinite,s.sigma[j].isFinite else{shade();continue}
                let u=x(s.xs[j],box)
                upper.append(CGPoint(x:u,y:y(s.truth[j]+s.sigma[j],box)))
                lower.append(CGPoint(x:u,y:y(s.truth[j]-s.sigma[j],box)))
            }
            shade()
        }
        func trace(_ source:SPSeries,_ a:[Double],_ color:Color,_ width:CGFloat,_ dash:[CGFloat]){
            var path=Path(),connected=false
            for j in source.xs.indices {
                guard a[j].isFinite else{connected=false;continue}
                let p=CGPoint(x:x(source.xs[j],box),y:y(a[j],box))
                if !connected || source.starts(j) {path.move(to:p)} else {path.addLine(to:p)}
                connected=true
            }
            ctx.stroke(path,with:.color(color),style:StrokeStyle(lineWidth:width,lineJoin:.round,dash:dash))
        }
        trace(s,s.fit,spTeal,2.2,[])
        trace(s,s.truth,spOrange,1.5,[5,4])
        if let b=ref {trace(b,b.fit,spPurple,1.9,[3,3])}
        let focus=indices.contains(selected) ? selected:indices.lowerBound
        let cursor=x(s.xs[focus],box)
        line(cursor,box.minY,cursor,box.maxY,spNavy.opacity(0.6),[3,3])
        for j in indices where s.observed[j].isFinite {
            let r:CGFloat=focus==j ? 4:indices.count>90 ? 1.65:2.5
            let dot=Path(ellipseIn:CGRect(x:x(s.xs[j],box)-r,y:y(s.observed[j],box)-r,width:2*r,height:2*r))
            ctx.fill(dot,with:.color(spBlue.opacity(focus==j ? 1:0.74)))
            if j==focus {ctx.stroke(dot,with:.color(.white),lineWidth:1)}
        }
        if let d=drag,indices.contains(d.lowerBound),indices.contains(d.upperBound) {
            let u=x(s.xs[d.lowerBound],box),v=x(s.xs[d.upperBound],box)
            ctx.fill(Path(CGRect(x:u,y:box.minY,width:v-u,height:box.height)),with:.color(spBlue.opacity(0.18)))
        }
    }
}

struct SignalPlot:View {
    let lang:AppLanguage
    let id:String
    let result:[String:Any]
    let baseline:[String:Any]?
    @Binding var channel:Int
    @State private var zoom:ClosedRange<Int>?
    @State private var drag:ClosedRange<Int>?
    @State private var band=true
    @State private var overlay=true
    private var labels:(String,String){
        let t=lang.t
        switch id{
        case "ts","cxrs":return (t("Wavelength","波长","波長","파장")+" / nm",t("Photoelectrons / pixel","光电子数 / 像素","光電子数 / 画素","광전자 수 / 픽셀"))
        case "ece":return (t("Frequency","接收频率","受信周波数","수신 주파수")+" / GHz",t("Brightness T","亮温","輝度温度","휘도 온도")+" / keV")
        case "bolo","sxr":return (t("Sightline","视线编号","視線番号","시선 번호"),t("Radiance","辐亮度","放射輝度","복사휘도")+" / W m⁻² sr⁻¹")
        default:return (t("Energy","能量","エネルギー","에너지")+" / keV",t("Counts / bin","计数 / 能道","計数 / ビン","계수 / 채널"))
        }
    }
    private func legend(_ label:String,_ color:Color,_ kind:Int)->some View {
        HStack(spacing:4){
            if kind==0 {Circle().fill(color).frame(width:6,height:6)}
            else {Rectangle().fill(color).frame(width:kind==1 ? 14:6,height:2)
                if kind==2 {Rectangle().fill(color).frame(width:5,height:2)}
            }
            Text(label).lineLimit(1)
        }
    }
    private func read(_ label:String,_ value:String,_ color:Color=spNavy)->some View{
        HStack(spacing:4){
            Text(label).foregroundStyle(spGray)
            Text(value).fontWeight(.semibold).foregroundStyle(color)
        }.lineLimit(1).minimumScaleFactor(0.78)
    }
    private func readout(_ p:SPGrid)->some View {
        let t=lang.t, s=p.s
        let i=p.indices.contains(channel) ? channel:p.indices.lowerBound
        let other=p.ref.flatMap { r -> Double? in
            guard let k=r.xs.firstIndex(where:{abs($0-s.xs[i])<1e-9}) else{return nil}
            return r.fit[k]
        }
        return VStack(alignment:.leading,spacing:4){
            HStack(spacing:12){
                read(labels.0,spNumber(s.xs[i],7))
                Spacer(minLength:0)
                if !s.visible.isEmpty {
                    Text(s.visible[i] ? t("Visible","可达","通過","도달"):t("Cutoff","截止","遮断","차단"))
                        .foregroundStyle(s.visible[i] ? spTeal:spOrange)
                } else if s.angles.count==s.xs.count {
                    read("θ",spNumber(s.angles[i])+"°")
                } else if let b=other { read(t("Ref.","对照","基準","기준"),spNumber(b),spPurple) }
            }
            HStack(spacing:5){
                read(t("Obs.","观测","観測","관측"),spNumber(s.observed[i],4),spBlue)
                Spacer(minLength:0)
                read(t("Fit","拟合","推定","추정"),spNumber(s.fit[i],4),spTeal)
                Spacer(minLength:0)
                read("σ",spNumber(s.sigma[i],3),spNavy)
            }
        }.font(.system(size:11).monospacedDigit()).padding(.horizontal,9).padding(.vertical,7)
            .background(spTeal.opacity(0.06),in:RoundedRectangle(cornerRadius:6))
    }
    private func plot(_ s:SPSeries)->some View {
        let t=lang.t
        let candidate=baseline.flatMap(SPSeries.init)
        let matched=candidate.flatMap{s.compatible($0,id:id) ? $0:nil}
        let p=SPGrid(s,overlay ? matched:nil,zoom,band)
        return VStack(alignment:.leading,spacing:5){
            HStack(spacing:6){
                Text(labels.1).fontWeight(.medium).lineLimit(1).minimumScaleFactor(0.75)
                Spacer(minLength:0)
                Toggle("±σ",isOn:$band).toggleStyle(.checkbox)
                    .help(t("Noise around noiseless signal","无噪声曲线的噪声标准差带","信号の雑音標準偏差","신호의 잡음 표준편차"))
                Button {zoom=nil;drag=nil} label:{Image(systemName:"arrow.up.left.and.arrow.down.right")}
                    .disabled(zoom==nil).help(t("Reset zoom","重置缩放","ズーム解除","확대 초기화"))
            }.controlSize(.small)
            HStack(spacing:9){
                legend(t("Observed","观测","観測","관측"),spBlue,0)
                legend(t("Fit","拟合","推定","추정"),spTeal,1)
                legend(t("Ideal","无噪声","無雑音","무잡음"),spOrange,2)
                if matched != nil {
                    Toggle(t("Ref.","对照","基準","기준"),isOn:$overlay)
                        .toggleStyle(.checkbox).controlSize(.small).tint(spPurple).foregroundStyle(spPurple)
                }
            }.font(.system(size:10.5)).minimumScaleFactor(0.78)
            GeometryReader {geo in
                Canvas { c,size in p.draw(&c,size,channel,drag) }
                    .contentShape(Rectangle())
                    .onContinuousHover { phase in
                        if case .active(let location)=phase,drag==nil,p.bounds(geo.size).contains(location){
                            let i=p.near(location.x,geo.size)
                            if channel != i {channel=i}
                        }
                    }
                    .gesture(DragGesture(minimumDistance:0).onChanged { v in
                        let a=p.near(v.startLocation.x,geo.size),b=p.near(v.location.x,geo.size)
                        drag=min(a,b)...max(a,b)
                        if channel != b {channel=b}
                    }.onEnded { v in
                        if let d=drag,d.count>=3,abs(v.translation.width)>8 {zoom=d;channel=(d.lowerBound+d.upperBound)/2}
                        drag=nil
                    })
                    .accessibilityLabel(Text(labels.1+" · "+labels.0))
                    .accessibilityValue(Text(spNumber(s.observed[p.indices.contains(channel) ? channel:p.indices.lowerBound])))
            }
            Text(labels.0).frame(maxWidth:.infinity).foregroundStyle(spGray)
            readout(p)
            if baseline != nil && matched==nil {
                Text(t("Reference hidden: incompatible axes or channels.","坐标或通道不兼容，对照曲线已隐藏。","軸またはチャネルが異なるため基準を非表示。","축 또는 채널이 달라 기준선을 숨겼습니다.")).foregroundStyle(spOrange)
            }else{
                Text(t("Hover to inspect · Drag to zoom","悬停查看读数 · 拖动放大区间","ホバーで値を表示 · ドラッグで拡大","마우스로 값 확인 · 드래그로 확대")).foregroundStyle(spGray)
            }
        }.font(.system(size:11)).foregroundStyle(spNavy).tint(spTeal)
            .onChange(of:id){_,_ in zoom=nil;drag=nil}
            .onChange(of:s.xs){_,_ in zoom=nil;drag=nil}
    }
    var body:some View {
        Group {
            if let s=SPSeries(result){plot(s)}
            else {Text(lang.t("Signal unavailable","无可用信号","信号なし","신호 없음")).foregroundStyle(spGray)}
        }.frame(maxWidth:.infinity,maxHeight:345)
    }
}
