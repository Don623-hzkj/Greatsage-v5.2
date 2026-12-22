import SwiftUI

// All slices use the same z-major mesh and the same physical scale on both axes.
private let plasmaRamp = [0x15395f, 0x185483, 0x0b8397, 0x13ae9c, 0x67d5ac, 0xd7e683, 0xffcc5a]
private func plasmaRGB(_ hex:Int) -> Color {
    Color(.sRGB,red:Double(hex >> 16)/255,green:Double(hex >> 8 & 255)/255,blue:Double(hex & 255)/255)
}
private let mapInk = plasmaRGB(0xb8cedf)
private let mapSelected = plasmaRGB(0xf98550)
private let plasmaLUT:[[UInt8]] = (0...512).map { index in
    let x=Double(index)*Double(plasmaRamp.count-1)/512
    let i=min(Int(x),plasmaRamp.count-2)
    let f=x-Double(i)
    return [16,8,0].map { shift in
        let a=Double((plasmaRamp[i] >> shift) & 255)
        let b=Double((plasmaRamp[i+1] >> shift) & 255)
        return UInt8((a+(b-a)*f).rounded())
    }
}

private struct PlasmaSlice {
    let r,z,shape,points:[Double]
    let contours:[[[Double]]],limiter:[[Double]]
    let images:[[Double]]
    let maximum:Double
    init(lib:[String:Any],result:[String:Any],ip:Double) {
        let grid=lib["spatial"] as? [String:Any] ?? [:]
        let nodes=(lib["ip"] as? [Double] ?? []) + [lib["truth_ip"] as? Double ?? 607.5]
        let index=nodes.indices.min{abs(nodes[$0]-ip)<abs(nodes[$1]-ip)} ?? 0
        func selected<T>(_ data:Any?, default fallback:T) -> T {
            guard let list=data as? [Any],list.indices.contains(index) else{return fallback}
            return list[index] as? T ?? fallback
        }
        r=grid["r"] as? [Double] ?? []
        z=grid["z"] as? [Double] ?? []
        shape=selected(grid["shapes"],default:[])
        contours=selected(lib["contours"],default:[])
        limiter=lib["limiter"] as? [[Double]] ?? []
        points=lib["points"] as? [Double] ?? []
        let mapped=(result["maps"] as? [[String:Any]] ?? []).compactMap{$0["values"] as? [Double]}
        images=mapped.isEmpty ? [result["field"] as? [Double] ?? []] : Array(mapped.prefix(2))
        maximum=images.reduce(0.0){max($0,$1.max() ?? 0)}
    }
    var valid:Bool {
        let size=r.count*z.count
        return r.count>=2 && z.count>=2 && shape.count==size &&
            images.allSatisfy{$0.count==size} && maximum.isFinite
    }
    // Map each grid sample to a calibrated sRGB colour; the display only
    // interpolates between texel centres. The exterior remains transparent.
    func raster(_ index:Int) -> Image? {
        let values=images[index]
        var bytes=[UInt8](repeating:0,count:values.count*4)
        for p in values.indices where shape[p]>0 && values[p].isFinite {
            let q=((z.count-1-p/r.count)*r.count+p%r.count)*4
            let level=maximum>0 ? min(1,max(0,values[p]/maximum)) : 0
            let rgb=plasmaLUT[Int((level*512).rounded())]
            bytes[q]=rgb[0];bytes[q+1]=rgb[1];bytes[q+2]=rgb[2];bytes[q+3]=255
        }
        guard let provider=CGDataProvider(data:Data(bytes) as CFData),
              let image=CGImage(width:r.count,height:z.count,bitsPerComponent:8,bitsPerPixel:32,
                bytesPerRow:r.count*4,space:CGColorSpace(name:CGColorSpace.sRGB)!,
                bitmapInfo:CGBitmapInfo(rawValue:CGImageAlphaInfo.premultipliedLast.rawValue),
                provider:provider,decode:nil,shouldInterpolate:true,intent:.defaultIntent) else{return nil}
        return Image(decorative:image,scale:1).interpolation(.high)
    }
}

private struct PlasmaProjection {
    let unit:CGFloat,center:CGPoint
    init(_ size:CGSize) {
        unit=max(0.1,min((size.width-30)/2,(size.height-30)/3.3))
        center=CGPoint(x:size.width/2+8,y:size.height/2-2)
    }
    func at(_ r:Double,_ z:Double)->CGPoint {
        CGPoint(x:center.x+(r-1)*unit,y:center.y-z*unit)
    }
    var frame:CGRect {
        CGRect(origin:at(0,1.65),size:CGSize(width:2*unit,height:3.3*unit))
    }
    func path(_ points:[[Double]]) -> Path {
        var p=Path()
        p.addLines(points.compactMap{$0.count>=2 ? at($0[0],$0[1]) : nil})
        return p
    }
}

struct PlasmaMap: View {
    let lang:AppLanguage
    let id:String
    let lib:[String:Any]
    let result:[String:Any]
    let params:[String:Double]
    let channel:Int
    let pick:(Int)->Void

    private var samples:Bool { id=="ts" || id=="cxrs" }
    private var radiation:Bool { id=="sxr" || id=="bolo" }
    private var selected:Int {(result["point"] as? Int) ?? Int(params["point"] ?? 0)}
    private var ray:(degrees:Double,offset:Double)? {
        guard let list=result["channels"] as? [[String:Any]],list.indices.contains(channel),
              let angle=list[channel]["normal_deg"] as? Double,
              let offset=list[channel]["offset_m"] as? Double else {return nil}
        return (angle,offset)
    }
    private var unit:String {
        if radiation {return lang.t("W/m³","W/m³","W/m³","W/m³")}
        if id=="neutron" {return lang.t("s⁻¹ m⁻³","s⁻¹ m⁻³","s⁻¹ m⁻³","s⁻¹ m⁻³")}
        return lang.t("keV","keV","keV","keV")
    }
    private func title(_ i:Int)->String {
        if radiation {
            return i==0 ? lang.t("Input emissivity","合成发射率","入力放射率","입력 방사율")
                        : lang.t("Reconstruction","重建发射率","再構成放射率","재구성 방사율")
        }
        if id=="neutron" {return lang.t("Neutron emissivity","中子发射率","中性子放出率密度","중성자 방출률 밀도")}
        if id=="cxrs" {return lang.t("Ion temperature Tᵢ","离子温度 Tᵢ","イオン温度 Tᵢ","이온 온도 Tᵢ")}
        return lang.t("Electron temperature Tₑ","电子温度 Tₑ","電子温度 Tₑ","전자 온도 Tₑ")
    }

    var body: some View {
        let slice=PlasmaSlice(lib:lib,result:result,ip:params["ip"] ?? 607.5)
        VStack(spacing:5) {
            if slice.valid {
                HStack(spacing:4) {
                    ForEach(slice.images.indices,id:\.self) { i in
                        VStack(spacing:2) {
                            Text(title(i)).font(.system(size:11.5,weight:.semibold))
                                .lineLimit(1).minimumScaleFactor(0.78).foregroundStyle(.white)
                            singleMap(slice,i).accessibilityLabel(title(i))
                        }
                    }
                }
                if id=="ece" {
                    HStack(spacing:5) {
                        Circle().fill(.white).frame(width:6,height:6)
                        Text(lang.t("Visible","可见","可視","가시"))
                        Circle().fill(mapSelected).frame(width:6,height:6)
                        Text(lang.t("Blocked","截止","遮断","차단"))
                    }
                } else if samples && slice.points.indices.contains(selected) {
                    HStack(spacing:5) {
                        Circle().fill(mapSelected).frame(width:7,height:7)
                        Text(lang.t("Sample","测点","測定点","측정점")+" \(selected+1)")
                        Text(String(format:lang.t("·  R %.2f m","·  R %.2f m","·  R %.2f m","·  R %.2f m"),slice.points[selected]))
                    }.lineLimit(1)
                } else if let line=ray {
                    HStack(spacing:5) {
                        Capsule().fill(mapSelected).frame(width:14,height:2)
                        Text(lang.t("Sightline","视线","視線","시선")+" \(channel+1)")
                        Text(lang.t("·  Normal","·  法向","·  法線","·  법선")+String(format:" %.0f°",line.degrees))
                    }
                }
                HStack(spacing:6) {
                    Text("0")
                    LinearGradient(colors:plasmaRamp.map(plasmaRGB),startPoint:.leading,endPoint:.trailing)
                        .frame(height:7).clipShape(Capsule())
                    Text(String(format:"%.4g",slice.maximum)+" "+unit).fixedSize()
                }.padding(.horizontal,4)
            } else {
                Text(lang.t("Grid unavailable","缺少网格数据","格子データなし","격자 데이터 없음"))
                    .frame(maxWidth:.infinity,maxHeight:.infinity)
            }
        }.padding(.vertical,9).padding(.horizontal,7)
            .font(.system(size:10.5,weight:.medium)).monospacedDigit().foregroundStyle(mapInk)
            .background(plasmaRGB(0x0d2238),in:RoundedRectangle(cornerRadius:8))
    }

    private func singleMap(_ slice:PlasmaSlice,_ index:Int) -> some View {
        let image=slice.raster(index)
        return GeometryReader { proxy in
            let projection=PlasmaProjection(proxy.size)
            Canvas { ctx,_ in
                drawGrid(&ctx,projection)
                let dr=(slice.r[1]-slice.r[0])/2, dz=(slice.z[1]-slice.z[0])/2
                if let image {
                    let top=projection.at(slice.r[0]-dr,slice.z.last!+dz)
                    let bot=projection.at(slice.r.last!+dr,slice.z[0]-dz)
                    ctx.draw(image,in:CGRect(x:top.x,y:top.y,width:bot.x-top.x,height:bot.y-top.y))
                }
                if samples || id=="ece" {
                    for curve in slice.contours {
                        ctx.stroke(projection.path(curve),with:.color(.white.opacity(0.48)),lineWidth:0.55)
                    }
                }
                ctx.stroke(projection.path(slice.limiter),with:.color(mapInk.opacity(0.85)),lineWidth:1.15)
                drawSelection(&ctx,projection,slice)
            }
            .contentShape(Rectangle())
            .onTapGesture { p in
                guard samples,abs(p.y-projection.center.y)<15 else {return}
                let distances=slice.points.map{abs(projection.at($0,0).x-p.x)}
                if let nearest=distances.indices.min(by:{distances[$0]<distances[$1]}),distances[nearest]<12 {
                    pick(nearest)
                }
            }.help(samples ? lang.t("Click a midplane sample","点击中平面测点","中央面の測定点を選択","중앙면 측정점 선택") : title(index))
        }
    }

    private func drawGrid(_ ctx:inout GraphicsContext,_ p:PlasmaProjection) {
        func text(_ label:String,_ position:CGPoint) {
            ctx.draw(Text(label).font(.system(size:9.5).monospacedDigit()).foregroundColor(mapInk),at:position)
        }
        for z in [-1.5,-1.0,-0.5,0,0.5,1,1.5] {
            let start=p.at(0,z)
            ctx.stroke(p.path([[0,z],[2,z]]),with:.color(.white.opacity(z==0 ? 0.27:0.1)),lineWidth:0.6)
            if abs(z)==1 || z==0 {text(String(Int(z)),CGPoint(x:start.x-8,y:start.y))}
        }
        for r in [0.0,0.5,1,1.5,2] {
            let pos=p.at(r,-1.65)
            ctx.stroke(p.path([[r,-1.65],[r,1.65]]),with:.color(.white.opacity(0.12)),lineWidth:0.6)
            if r>0 && r<2 {text(String(format:"%g",r),CGPoint(x:pos.x,y:pos.y+9))}
        }
        text(lang.t("Z/m","Z/m","Z/m","Z/m"),CGPoint(x:p.frame.minX,y:p.frame.minY-6))
        text(lang.t("R/m","R/m","R/m","R/m"),CGPoint(x:p.frame.maxX-1,y:p.frame.maxY+9))
    }

    private func drawSelection(_ c:inout GraphicsContext,_ p:PlasmaProjection,_ slice:PlasmaSlice) {
        let dark=plasmaRGB(0x0b2138)
        if samples {
            for (i,r) in slice.points.enumerated() {
                let center=p.at(r,0), radius:CGFloat=i==selected ? 4.2 : 2.5
                let circle=Path(ellipseIn:CGRect(x:center.x-radius,y:center.y-radius,width:2*radius,height:2*radius))
                c.fill(circle,with:.color(i==selected ? mapSelected : dark))
                c.stroke(circle,with:.color(.white),lineWidth:i==selected ? 1.45 : 0.9)
            }
        } else if id=="ece",let radii=result["radius_m"] as? [Double],let visible=result["accessible"] as? [Bool] {
            let width=p.unit*(slice.r[1]-slice.r[0])
            for (i,r) in radii.enumerated() where visible.indices.contains(i) {
                let pt=p.at(r,0)
                let strip=Path(CGRect(x:pt.x-width/2,y:pt.y-2.6,width:width,height:5.2))
                c.fill(strip,with:.color(visible[i] ? .white : mapSelected))
                c.stroke(strip,with:.color(dark.opacity(0.45)),lineWidth:0.4)
            }
            if radii.indices.contains(channel) {
                let pt=p.at(radii[channel],0)
                var cursor=Path()
                cursor.move(to:CGPoint(x:pt.x,y:pt.y-2.5))
                cursor.addLine(to:CGPoint(x:pt.x-4,y:pt.y-10))
                cursor.addLine(to:CGPoint(x:pt.x+4,y:pt.y-10))
                cursor.closeSubpath()
                c.fill(cursor,with:.color(dark)); c.stroke(cursor,with:.color(.white),lineWidth:0.8)
            }
        } else if let line=ray {
            // Unit normal n and tangent d give x = q n + s d in the displayed R-Z plane.
            let a=line.degrees * Double.pi/180, nx=cos(a), nz=sin(a)
            let r=nx*line.offset,z=nz*line.offset
            let rayPath=p.path([[r-5*nz,z+5*nx],[r+5*nz,z-5*nx]])
            c.clip(to:Path(p.frame))
            c.stroke(rayPath,with:.color(dark.opacity(0.75)),lineWidth:2.7)
            c.stroke(rayPath,with:.color(mapSelected),lineWidth:1.5)
        }
    }
}
