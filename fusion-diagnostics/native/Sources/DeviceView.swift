import SwiftUI
import SceneKit
import simd

// R and Z are stored in metres. The full toroidal model uses y as its vertical axis.
private struct DeviceGeometry {
    let current: Double
    let surfaces: [[CGPoint]]
    let limiter, probes, loops: [CGPoint]
    let chords, samples: [Double]
    init(_ lib: [String: Any], _ ip: Double) {
        let nodes = (lib["ip"] as? [Double] ?? []) + [lib["truth_ip"] as? Double ?? 607.5]
        let best = nodes.indices.min { abs(nodes[$0] - ip) < abs(nodes[$1] - ip) } ?? 0
        current = nodes[best]
        func pairs(_ array: [[Double]]) -> [CGPoint] {
            array.compactMap { $0.count >= 2 ? CGPoint(x: $0[0], y: $0[1]) : nil }
        }
        let blocks = lib["contours"] as? [[[[Double]]]] ?? []
        surfaces = blocks.indices.contains(best) ? blocks[best].map(pairs).filter { $0.count > 3 } : []
        limiter = pairs(lib["limiter"] as? [[Double]] ?? [])
        probes = pairs(lib["pickup_rz"] as? [[Double]] ?? [])
        loops = pairs(lib["loop_rz"] as? [[Double]] ?? [])
        chords = lib["chord_r"] as? [Double] ?? []
        samples = lib["points"] as? [Double] ?? []
    }
    var counts: [Int] { [surfaces.count,limiter.isEmpty ? 0 : 1,probes.count,loops.count,chords.count,samples.count] }
}

private func deviceColor(_ rgb: Int) -> NSColor {
    NSColor(srgbRed: CGFloat(rgb >> 16)/255, green: CGFloat(rgb >> 8 & 255)/255,
            blue: CGFloat(rgb & 255)/255, alpha: 1)
}
private let layerColors = [0x28caba,0x8aa7c2,0xf69a61,0xffcf64,0x87c3ff,0xfaebce]
private let sectionColors = [0x073852,0x094c64,0x0a6576,0x097f84,0x109c96,0x32bfa9,0x90ebc9]

struct DeviceView: View {
    let lang: AppLanguage
    let lib: [String:Any]
    let ip: Double
    @State private var mode = 0
    @State private var hidden = Set<Int>()
    @State private var command = 0
    @State private var factor: Double = 1
    private var names: [String] {
        [lang.t("Flux surfaces","磁通面","磁気面","자기면"),
         lang.t("Limiter","限位器","リミター","리미터"),
         lang.t("Magnetic probes","磁探针","磁気プローブ","자기 탐침"),
         lang.t("Flux loops","磁通环","磁束ループ","자속 루프"),
         lang.t("Interferometer","干涉弦","干渉計","간섭계"),
         lang.t("Local samples","局域测点","局所測定点","국소 측정점")]
    }
    var body: some View {
        let data = DeviceGeometry(lib,ip)
        VStack(alignment:.leading,spacing:12) {
            HStack(spacing:12) {
                VStack(alignment:.leading,spacing:3) {
                    Text(lang.t("Device geometry","装置几何","装置形状","장치 형상")).font(.title2.weight(.semibold))
                    Text(lang.t("MAST-U-like  ·  Nearest equilibrium","类 MAST-U  ·  最近平衡节点","MAST-U 型  ·  最も近い平衡点","MAST-U형  ·  최근접 평형점") + String(format:"  %.1f kA",data.current))
                        .font(.callout).foregroundStyle(.secondary)
                }
                Spacer(minLength:2)
                Picker("",selection:$mode) {
                    Text(lang.t("Cutaway","剖切","切り欠き","절개")).tag(0)
                    Text(lang.t("Full torus","整环","全周","전체")).tag(1)
                    Text(lang.t("R–Z section","R–Z 截面","R–Z 断面","R–Z 단면")).tag(2)
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Button {
                    mode = 0; hidden.removeAll(); factor = 1; command += 1
                } label: {
                    Label(lang.t("Reset","复位","リセット","초기화"),systemImage:"arrow.counterclockwise")
                }
            }
            HStack(alignment:.top,spacing:12) {
                ZStack {
                    if mode == 2 {
                        DeviceSection(data:data,hidden:hidden,lang:lang,axes:true).padding(16)
                    } else {
                        DeviceRenderer(data:data,full:mode==1,hidden:hidden,command:command,factor:factor)
                        VStack {
                            Spacer()
                            HStack {
                                Text(lang.t("Drag to orbit   ·   Scroll to zoom","拖动旋转   ·   滚动缩放","ドラッグで回転   ·   スクロールで拡大","드래그 회전   ·   스크롤 확대"))
                                    .foregroundStyle(Color.white.opacity(0.8)).font(.callout)
                                    .padding(.horizontal,10).padding(.vertical,6)
                                    .background(Color.black.opacity(0.28),in:RoundedRectangle(cornerRadius:6))
                                Spacer()
                                HStack(spacing:8) {
                                    zoomButton("minus", lang.t("Zoom out","缩小","縮小","축소"),0.82)
                                    zoomButton("plus", lang.t("Zoom in","放大","拡大","확대"),1.22)
                                }
                            }.padding(14)
                        }
                    }
                }
                .frame(maxWidth:.infinity,maxHeight:.infinity)
                .background(Color(nsColor:deviceColor(0x0c2035)))
                .clipShape(RoundedRectangle(cornerRadius:9))
                VStack(alignment:.leading,spacing:9) {
                    Text(lang.t("Visible layers","可见图层","表示レイヤー","표시 레이어")).font(.headline)
                    ForEach(0..<6,id:\.self) { n in
                        Button {
                            if !hidden.insert(n).inserted { hidden.remove(n) }
                        } label: {
                            HStack(spacing:9) {
                                RoundedRectangle(cornerRadius:3)
                                    .fill(Color(nsColor:deviceColor(layerColors[n])))
                                    .overlay(RoundedRectangle(cornerRadius:3).stroke(.black.opacity(0.12)))
                                    .frame(width:12,height:12)
                                Text(names[n]).lineLimit(1).minimumScaleFactor(0.8)
                                Spacer(minLength:2)
                                Text(String(data.counts[n])).foregroundStyle(.secondary).monospacedDigit()
                                Image(systemName:hidden.contains(n) ? "eye.slash" : "eye")
                                    .frame(width:18).foregroundStyle(.secondary)
                            }.padding(.vertical,3).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .opacity(hidden.contains(n) ? 0.5 : 1)
                        .accessibilityValue(hidden.contains(n) ? lang.t("Hidden","隐藏","非表示","숨김") : lang.t("Visible","显示","表示","표시"))
                    }
                    Divider()
                    Text(lang.t("R–Z reference","R–Z 参考截面","R–Z 参照断面","R–Z 기준 단면")).font(.headline)
                    DeviceSection(data:data,hidden:hidden,lang:lang,axes:false)
                        .padding(7).frame(maxWidth:.infinity,maxHeight:.infinity)
                        .background(Color(nsColor:deviceColor(0x10263c)),in:RoundedRectangle(cornerRadius:6))
                    Text(lang.t("Axisymmetric sweep. Markers share one reference plane. No coil model.",
                                "由轴对称截面旋转生成。标记统一放在参考截面，未建模线圈。",
                                "軸対称の回転形状。測定点は同じ参照面に表示し、コイルは含みません。",
                                "축대칭 회전 형상입니다. 측정점은 같은 기준면에 표시하며 코일은 포함하지 않습니다."))
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                }.padding(14).frame(width:214)
                .background(.white,in:RoundedRectangle(cornerRadius:8))
                .overlay(RoundedRectangle(cornerRadius:8).stroke(Color.secondary.opacity(0.22)))
            }
        }
    }
    private func zoomButton(_ symbol:String,_ label:String,_ ratio:Double) -> some View {
        Button { factor = ratio; command += 1 } label: {
            Image(systemName:symbol).font(.system(size:15,weight:.medium)).frame(width:30,height:30)
                .foregroundStyle(.white).background(.white.opacity(0.14),in:RoundedRectangle(cornerRadius:6))
        }.buttonStyle(.plain).help(label).accessibilityLabel(label)
    }
}

private struct DeviceSection: View {
    let data: DeviceGeometry
    let hidden: Set<Int>
    let lang: AppLanguage
    let axes: Bool
    var body: some View {
        Canvas { c,size in
            let scale = max(0.1,min((size.width-(axes ? 65 : 4))/2.0,(size.height-(axes ? 56 : 4))/4.4))
            func map(_ p:CGPoint)->CGPoint {
                CGPoint(x:size.width/2+(p.x-1)*scale,y:size.height/2-p.y*scale)
            }
            func color(_ n:Int)->Color { Color(nsColor:deviceColor(layerColors[n])) }
            func path(_ points:[CGPoint])->Path {
                var p=Path(); p.addLines(points.map(map)); return p
            }
            for r in [0.0,0.5,1,1.5,2] {
                let a=map(CGPoint(x:r,y:-2.2)), b=map(CGPoint(x:r,y:2.2))
                var p=Path();p.move(to:a);p.addLine(to:b)
                c.stroke(p,with:.color(.white.opacity(0.11)),lineWidth:1)
                if axes { c.draw(Text(String(format:"%g",r)).font(.caption).foregroundColor(.white),at:CGPoint(x:a.x,y:a.y+12)) }
            }
            for z in -2...2 {
                let a=map(CGPoint(x:0,y:z)),b=map(CGPoint(x:2,y:z))
                var p=Path();p.move(to:a);p.addLine(to:b)
                c.stroke(p,with:.color(.white.opacity(0.11)),lineWidth:1)
                if axes { c.draw(Text(String(z)).font(.caption).foregroundColor(.white),at:CGPoint(x:a.x-14,y:a.y)) }
            }
            if axes {
                c.draw(Text(lang.t("Z / m","Z / m","Z / m","Z / m")).font(.caption).foregroundColor(.white),at:CGPoint(x:size.width/2-scale,y:10))
                c.draw(Text(lang.t("R / m","R / m","R / m","R / m")).font(.caption).foregroundColor(.white),at:CGPoint(x:size.width/2,y:size.height-7))
            }
            if !hidden.contains(0) {
                for (i,curve) in data.surfaces.enumerated() {
                    let outline=path(curve)
                    c.fill(outline,with:.color(Color(nsColor:deviceColor(sectionColors[min(i,6)]))))
                    c.stroke(outline,with:.color(color(0)),lineWidth:axes ? 1.2 : 0.6)
                }
            }
            if !hidden.contains(1) { c.stroke(path(data.limiter),with:.color(color(1)),lineWidth:axes ? 2 : 1) }
            if !hidden.contains(4) {
                for r in data.chords {
                    c.stroke(path([CGPoint(x:r,y:-2.2),CGPoint(x:r,y:2.2)]),with:.color(color(4).opacity(0.8)),
                             style:StrokeStyle(lineWidth:axes ? 1.25 : 0.6,dash:axes ? [5,3] : [2,2]))
                }
            }
            func markers(_ pts:[CGPoint],_ n:Int) {
                if hidden.contains(n){return}
                let r:CGFloat = axes ? 4.5 : 2.2
                for p in pts.map(map) {
                    let box=CGRect(x:p.x-r,y:p.y-r,width:2*r,height:2*r)
                    let outline=n==3 ? Path(box) : Path(ellipseIn:box)
                    c.fill(outline,with:.color(color(n)))
                    c.stroke(outline,with:.color(.black.opacity(0.35)),lineWidth:0.7)
                }
            }
            markers(data.probes,2); markers(data.loops,3); markers(data.samples.map{CGPoint(x:$0,y:0)},5)
        }
    }
}

private struct DeviceRenderer: NSViewRepresentable {
    let data: DeviceGeometry
    let full: Bool
    let hidden: Set<Int>
    let command: Int
    let factor: Double
    func makeNSView(context:Context)->DeviceScene {
        let view=DeviceScene(frame:.zero)
        view.lastCommand=command
        return view
    }
    func updateNSView(_ view:DeviceScene,context:Context) {
        if view.current != data.current || view.full != full { view.rebuild(data,full:full) }
        for (n,node) in view.groups.enumerated() { node.isHidden=hidden.contains(n) }
        if view.lastCommand != command {
            view.lastCommand=command
            if factor == 1 { view.reset() } else { view.zoom(factor) }
        }
    }
}

private final class DeviceScene: SCNView {
    typealias Vec = SIMD3<Float>
    var groups = [SCNNode]()
    var lastCommand = 0
    var current = Double.nan, full=false
    private let cameraNode=SCNNode()
    private var yaw=0.21, tilt=0.64, magnification=1.0
    private var lastPoint=NSPoint.zero

    override func layout() {
        super.layout()
        positionCamera()
    }
    func reset(){ yaw=0.21;tilt=0.64;magnification=1;positionCamera() }
    func zoom(_ scale:Double) { magnification=min(5,max(0.5,magnification*scale));positionCamera() }
    private func positionCamera() {
        guard let cam=cameraNode.camera,bounds.height>1,bounds.width>1 else{return}
        SCNTransaction.begin(); SCNTransaction.disableActions=true
        cameraNode.position=SCNVector3(9*sin(yaw)*cos(tilt),9*sin(tilt),9*cos(yaw)*cos(tilt))
        cameraNode.look(at:SCNVector3Zero)
        cam.orthographicScale=max(2.52,2.0*bounds.height/bounds.width)/magnification
        SCNTransaction.commit()
        needsDisplay=true
    }
    override func mouseDown(with event:NSEvent){lastPoint=event.locationInWindow}
    override func mouseDragged(with event:NSEvent) {
        let p=event.locationInWindow
        yaw-=(p.x-lastPoint.x)*0.008
        tilt=min(1.5,max(-1.5,tilt-(p.y-lastPoint.y)*0.008))
        lastPoint=p;positionCamera()
    }
    override func scrollWheel(with event:NSEvent) {
        zoom(exp(event.scrollingDeltaY*(event.hasPreciseScrollingDeltas ? 0.005 : 0.045)))
    }
    override func magnify(with event:NSEvent) { zoom(1+event.magnification) }

    private func put(_ geometry:SCNGeometry,_ group:Int,_ rgb:Int,lit:Bool=false)->SCNNode {
        let m=SCNMaterial()
        m.diffuse.contents=deviceColor(rgb)
        m.lightingModel=lit ? .blinn : .constant
        m.isDoubleSided=true
        if lit {
            m.specular.contents=NSColor(white:0.36,alpha:1)
            m.shininess=0.38
            m.emission.contents=deviceColor(rgb).blended(withFraction:0.84,of:.black)
        }
        geometry.materials=[m]
        let node=SCNNode(geometry:geometry)
        groups[group].addChildNode(node)
        return node
    }
    private func rotate(_ point:CGPoint,_ angle:Float)->Vec {
        Vec(Float(point.x)*cos(angle),Float(point.y),Float(point.x)*sin(angle))
    }
    private func vectors(_ a:[Vec])->[SCNVector3] { a.map{SCNVector3($0.x,$0.y,$0.z)} }
    private func mesh(_ xyz:[Vec],_ normals:[Vec],_ indices:[Int32],_ layer:Int,_ rgb:Int){
        let geo=SCNGeometry(sources:[SCNGeometrySource(vertices:vectors(xyz)),SCNGeometrySource(normals:vectors(normals))],
                            elements:[SCNGeometryElement(indices:indices,primitiveType:.triangles)])
        _=put(geo,layer,rgb,lit:true)
    }
    private func quad(_ i:Int,_ n:Int,_ indices:inout [Int32]) {
        let a=Int32(i), b=Int32(i+n)
        indices += [a,b,a+1,a+1,b,b+1]
    }
    private func tube(_ points:[Vec],_ radius:Float,_ layer:Int,_ rgb:Int) {
        var v=[Vec](), normals=[Vec](), ids=[Int32]()
        var u=Vec(0,1,0)
        for i in points.indices {
            let tangent=points[min(i+1,points.count-1)]-points[max(i-1,0)]
            if simd_length_squared(tangent)<1e-14 {continue}
            let t=simd_normalize(tangent)
            if abs(simd_dot(t,u))>0.99 { u=abs(t.x)<0.8 ? Vec(1,0,0) : Vec(0,0,1) }
            let w=simd_normalize(simd_cross(t,u))
            u=simd_cross(w,t)
            let start=v.count
            for j in 0...6 {
                let a=Float(j)*Float.pi/3
                let n=cos(a)*u+sin(a)*w
                v.append(points[i]+radius*n);normals.append(n)
                if start>0 && j<6 {quad(start+j-7,7,&ids)}
            }
        }
        if !ids.isEmpty {mesh(v,normals,ids,layer,rgb)}
    }
    // Rotate a closed flux contour. Its R-Z normal follows the local tangent
    // rather than approximating the plasma by a round torus.
    private func shell(_ outline:[CGPoint],_ phi:[Float],_ rgb:Int){
        let n=outline.count-1
        var xyz=[Vec](), normals=[Vec](), ids=[Int32]()
        let area=(0..<n).reduce(0.0){a,i in a+outline[i].x*outline[i+1].y-outline[i].y*outline[i+1].x}
        let sign:Float = area > 0 ? 1 : -1
        for (j,a) in phi.enumerated() {
            for i in 0...n {
                let prev=outline[(i+n-1)%n], next=outline[(i+1)%n]
                let normal=CGPoint(x:next.y-prev.y,y:prev.x-next.x)
                xyz.append(rotate(outline[i],a))
                let raw=rotate(normal,a)
                normals.append(simd_length_squared(raw)>0 ? simd_normalize(raw)*sign : Vec(0,1,0))
                if i<n && j<phi.count-1 {quad(j*(n+1)+i,n+1,&ids)}
            }
        }
        // Keep front faces in the same direction as the vertex normals.
        if area>0 {ids.reverse()}
        mesh(xyz,normals,ids,0,rgb)
    }
    private func cap(_ curve:[CGPoint],at angle:Float,index:Int) {
        let path=NSBezierPath()
        path.move(to:curve[0])
        for p in curve.dropFirst(){path.line(to:p)}
        path.close()
        let node=put(SCNShape(path:path,extrusionDepth:0),0,sectionColors[min(index,6)])
        node.eulerAngles.y = -CGFloat(angle)
        tube(curve.map{rotate($0,angle)},index==0 ? 0.009 : 0.005,0,0x67eee1)
    }
    func rebuild(_ data:DeviceGeometry,full:Bool) {
        self.current=data.current;self.full=full
        let world=SCNScene()
        world.background.contents=deviceColor(0x0c2035)
        backgroundColor=deviceColor(0x0c2035)
        antialiasingMode = .multisampling4X
        groups=(0..<6).map {_ in let n=SCNNode(); world.rootNode.addChildNode(n);return n}
        let camera=SCNCamera()
        camera.usesOrthographicProjection=true
        camera.zNear=0.05;camera.zFar=30
        cameraNode.camera=camera
        cameraNode.removeFromParentNode()
        world.rootNode.addChildNode(cameraNode)
        func light(_ kind:SCNLight.LightType,_ power:CGFloat,_ color:Int,_ pos:SCNVector3) {
            let node=SCNNode(), lamp=SCNLight()
            lamp.type=kind;lamp.intensity=power;lamp.color=deviceColor(color)
            node.light=lamp;node.position=pos;node.look(at:SCNVector3Zero)
            world.rootNode.addChildNode(node)
        }
        light(.ambient,400,0xd6ecff,SCNVector3(0,3,1))
        light(.directional,900,0xffffff,SCNVector3(-5,6,4))
        light(.directional,650,0x92e4ff,SCNVector3(4,3,-4))

        let plane:Float=0.52
        let start:Float=full ? 0 : .pi-plane
        let span:Float=full ? 2 * .pi : .pi+2*plane
        let phi=(0...128).map{start+span*Float($0)/128}
        if let outer=data.surfaces.first {
            shell(outer,phi,0x0b817d)
            // Selected meridians follow the solved flux surface, not coil locations.
            for i in stride(from:8,to:128,by:8){
                tube(outer.map{rotate($0,phi[i])},0.0048,0,0x44bbbb)
            }
            let outermost=outer.max(by:{$0.x<$1.x})!
            let highest=outer.max(by:{$0.y<$1.y})!
            let lowest=outer.min(by:{$0.y<$1.y})!
            for p in [outermost,highest,lowest] {
                tube(phi.map{rotate(p,$0)},0.006,0,0x5edacd)
            }
            if !full {
                for (i,curve) in data.surfaces.enumerated(){
                    let delta=Float(i+1)*0.001
                    cap(curve,at:start-delta,index:i)
                    cap(curve,at:start+span+delta,index:i)
                }
            }
        }
        if data.limiter.count>2 {
            for i in stride(from:0,through:128,by:16){
                tube(data.limiter.map{rotate($0,phi[i])},i==0 || i==128 ? 0.011:0.006,1,0x7095b5)
            }
            for p in [data.limiter.max(by:{$0.y<$1.y}),data.limiter.min(by:{$0.y<$1.y})].compactMap({$0}) {
                tube(phi.map{rotate(p,$0)},0.006,1,0x89abc8)
            }
        }
        let sensorPlane = plane+0.035
        for p in data.probes {
            put(SCNSphere(radius:0.045),2,layerColors[2]).simdPosition=rotate(p,sensorPlane)
        }
        for p in data.loops {
            tube(phi.map{rotate(p,$0)},0.009,3,layerColors[3])
            put(SCNBox(width:0.067,height:0.067,length:0.067,chamferRadius:0.008),3,layerColors[3]).simdPosition=rotate(p,sensorPlane)
        }
        for r in data.chords {
            tube([rotate(CGPoint(x:r,y:-2.2),sensorPlane),rotate(CGPoint(x:r,y:2.2),sensorPlane)],0.005,4,layerColors[4])
        }
        for r in data.samples {
            put(SCNSphere(radius:0.033),5,layerColors[5]).simdPosition=rotate(CGPoint(x:r,y:0),sensorPlane)
        }
        scene=world;pointOfView=cameraNode
        positionCamera()
    }
}
