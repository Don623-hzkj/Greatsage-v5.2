import SwiftUI
import UniformTypeIdentifiers

let gsAccent = Color(red:0.015,green:0.485,blue:0.47)
let gsInk = Color(red:0.084,green:0.163,blue:0.257)
let gsPaper = Color(red:0.945,green:0.956,blue:0.971)
let gsRule = Color(red:0.846,green:0.881,blue:0.911)
let gsMuted = Color(red:0.315,green:0.407,blue:0.496)
let gsViolet = Color(red:0.45,green:0.28,blue:0.72)
func gsNumber(_ value:Double,_ digits:Int=2)->String {
    if !value.isFinite {return "—"}
    if abs(value)>=100000 || (abs(value)<0.0001 && value != 0) {return String(format:"%.3g",value)}
    return String(format:"%.*f",digits,value)
}
extension View {
    func gsCard(_ padding:CGFloat=16) -> some View {
        self.padding(padding).background(Color.white,in:RoundedRectangle(cornerRadius:9))
            .overlay(RoundedRectangle(cornerRadius:9).stroke(gsRule,lineWidth:0.8))
    }
}
enum GSPanel:String,Identifiable {case save,library,about;var id:String { rawValue }}
struct GSRecord:Identifiable {
    let id:String
    let name:String
    let notes:String
    let instrument:String
    let settings:GSParams
    let data:Data
    let created:String
    let legacy:Bool
    init(engine:NativeEngine,data:Data) throws {
        guard data.count<=16777216,let encoded=String(data:data,encoding:.utf8) else {throw GSFailure("size")}
        let item=try engine.call("parse",["text":encoded])
        guard let p=item["params"] as? GSParams,let instrument=item["id"] as? String,
              let n=item["name"] as? String else {throw GSFailure("format")}
        self.data=data; self.instrument=instrument;settings=p;name=n
        notes=item["notes"] as? String ?? "";created=item["createdAt"] as? String ?? ""
        id=item["key"] as? String ?? UUID().uuidString;legacy=item["legacy"] as? Bool ?? false
    }
}
@MainActor final class Studio:ObservableObject {
    let fleet:D6Catalog
    let openFleet:D6Catalog
    let lab:NativeEngine
    let defaults:GSParams
    let logo:NSImage
    let lib:GSData
    let root:URL
    let preview:Bool
    @Published var lang:AppLanguage { didSet { if !preview {UserDefaults.standard.set(lang.rawValue,forKey:"greatsage.language")} } }
    @Published var fleetCollection:FleetCollection = .open21
    @Published var invertDevice:String? = nil
    @Published var page="fleet"
    @Published var instrument="ts"
    @Published var visited=Set<String>()
    @Published var params:GSParams
    @Published var reference:GSParams?
    @Published var result:GSData=[:]
    @Published var refResult:GSData?
    @Published var working=false
    @Published var channel=0
    @Published var sheet:GSPanel?
    @Published var message:String?
    @Published var name=""
    @Published var notes=""
    @Published var records=[GSRecord]()
    @Published var unreadable=0
    @Published var linked:GSParams?
    @Published var linkCounter=0
    @Published var pending:GSRecord?
    @Published var lastSaved:GSParams?
    @Published var lastID:String?
    private var task:Task<Void,Never>?
    private var generation=0
    var t:(String,String,String,String)->String {lang.t}
    var synthetic:Bool {swIDs.contains(page)}
    var title:String {name.isEmpty ? t("MAST-U-like discharge","MAST-U-like 示例放电","MAST-U-like 模擬放電","MAST-U-like 모의 방전"):name}
    var isDirty:Bool {params != (lastSaved ?? defaults) || (lastID != nil && lastID != instrument)}
    var args:GSData {["params":params,"id":instrument]}
    init() throws {
        guard let assets=Bundle.main.resourceURL else{throw GSFailure("Bundle resources missing")}
        fleet=try D6Catalog(root:assets,collection:.t1)
        openFleet=try D6Catalog(root:assets,collection:.open21)
        let engine=try NativeEngine(root:assets)
        guard let initial=try engine.call("initial",[:]) as? GSParams, let geometry=engine.bundle["lib"] as? GSData,
              let mark=NSImage(contentsOf:assets.appendingPathComponent("Mark.png")) else {throw GSFailure("Resources incomplete")}
        lab=engine;defaults=initial;params=initial;lib=geometry;logo=mark
        #if GS_CAPTURE
        let env=ProcessInfo.processInfo.environment
        #else
        let env=[String:String]()
        #endif
        preview=env["GS_PREVIEW"] != nil
        lang=AppLanguage(rawValue:env["GS_LANGUAGE"] ?? UserDefaults.standard.string(forKey:"greatsage.language") ?? "zh") ?? .zh
        root=(preview ? FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString) : FileManager.default.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0]).appendingPathComponent("NucZ-Tec/Greatsage/Experiments",isDirectory:true)
        visited=["fleet"]
        if preview {let scene=env["GS_VIEW"] ?? "ts"; page=scene;if swIDs.contains(scene){instrument=scene};visited=[scene]}
        if env["GS_COMPARE"]=="1" {reference=initial;params["te0"]=3}
        compute()
    }
    func navigate(_ next:String){
        page=next
        if swIDs.contains(next){
            if next != instrument {result=[:];refResult=nil;instrument=next;compute()}
        }else{visited.insert(next)}
    }
    func apply(_ id:String,_ values:GSParams){
        if instrument != id {result=[:];refResult=nil}
        name="";notes="";lastSaved=nil;lastID=nil;instrument=id;params=values;page=id
        compute()
    }
    func set(_ key:String,_ value:Double){
        guard params[key] != value else{return}
        params[key]=value; compute(debounce:true)
    }
    func compute(debounce:Bool=false){
        generation+=1;let token=generation
        task?.cancel()
        let input=args,base=reference,id=instrument,engine=lab
        working=true
        task=Task {
            if debounce {try? await Task.sleep(nanoseconds:60_000_000)}
            if Task.isCancelled {return}
            do{
                let pair=try await Task.detached(priority:.userInitiated) { () throws -> (GSData,GSData?) in
                    let a=try engine.call("signal",input)
                    let b=try base.map {try engine.call("signal",["params":$0,"id":id])}
                    return (a,b)
                }.value
                guard token==generation else{return}
                result=pair.0;refResult=pair.1
                let values=result["truth"] as? [Double] ?? []
                channel=values.enumerated().max(by:{$0.element<$1.element})?.offset ?? 0
            }catch{
                guard token==generation else{return}
                result=[:];refResult=nil
                message=t("Calculation failed. Reset the settings.","计算失败，请恢复示例。","計算できません。設定を戻してください。","계산 실패. 설정을 초기화하세요.")
            }
            working=false
        }
    }
    func toggleReference(){reference=reference == nil ? params:nil;compute()}
    func transfer(){
        linked=params;linkCounter+=1;navigate("joint")
    }
    func chooseLanguage(_ l:AppLanguage){lang=l}
    func load(_ row:GSRecord){
        apply(row.instrument,row.settings);name=row.name;notes=row.notes
        lastSaved=row.settings;lastID=row.instrument;pending=nil;sheet=nil
    }
    func prepare(_ from:URL) throws ->GSRecord{
        guard let count=try from.resourceValues(forKeys:[.fileSizeKey]).fileSize,count<=16777216 else{throw GSFailure("size")}
        return try GSRecord(engine:lab,data:Data(contentsOf:from))
    }
    func invalidFile(){
        message=t("Cannot open experiment. Check the JSON format, checksum and model version. The current experiment has been kept.","无法导入，请检查 JSON 格式、校验值和模型版本。当前实验已保留。","形式、チェックサムまたはモデルの版が一致しません。現在の実験を保持しました。","JSON 형식, 체크섬, 모델 버전을 확인하세요. 현재 실험을 유지했습니다.")
    }
    func openFile(){
        let panel=NSOpenPanel();panel.allowedContentTypes=[.json];panel.allowsMultipleSelection=false
        guard panel.runModal() == .OK,let url=panel.url else{return}
        do{pending=try prepare(url)}catch{invalidFile()}
    }
    func reloadLibrary(){
        do {
            try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
            let urls=try FileManager.default.contentsOfDirectory(at:root,includingPropertiesForKeys:nil).filter{$0.pathExtension=="json"}
            records=urls.compactMap{try? prepare($0)}.sorted{$0.created>$1.created}
            unreadable=urls.count-records.count
        }catch{unreadable=1;records=[]}
    }
    func library(){reloadLibrary();sheet = .library}
    func archive(title:String,comment:String,export:Bool) throws{
        let data=try lab.bytes("record",["id":instrument,"params":params,"name":title,"notes":comment])
        let row=try GSRecord(engine:lab,data:data)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
        try data.write(to:root.appendingPathComponent(row.id+".json"),options:.atomic)
        name=title;notes=comment;lastSaved=params;lastID=instrument;sheet=nil
        if export {Task{await Task.yield();saveData(data,"Greatsage-"+instrument+".json")}}
    }
    func saveData(_ data:Data,_ filename:String) {
        let p=NSSavePanel();p.nameFieldStringValue=filename
        p.allowedContentTypes=[filename.hasSuffix(".csv") ? .commaSeparatedText:.json]
        guard p.runModal() == .OK,let url=p.url else{return}
        do{try data.write(to:url,options:.atomic)}catch{saveError()}
    }
    func saveError(){message=t("Could not save the file.","无法保存文件。","保存できません。","파일을 저장하지 못했습니다.")}
    func exportAll(){
        do{saveData(try lab.bytes("export",args),"Greatsage-six-diagnostics.json")}catch{saveError()}
    }
    func csv(){
        var lines=["diagnostic,R_m,x,x_unit,noiseless,observed,sigma,fit,pass_fraction,normal_deg,offset_m,signal_unit"]
        let unit=["ts":"nm","cxrs":"nm","ece":"GHz","neutron":"keV"][instrument] ?? "channel"
        let signal=["ts":"electrons/bin","cxrs":"electrons/bin","ece":"keV","neutron":"counts/bin"][instrument] ?? "W m^-2 sr^-1"
        for data in (result["spectra"] as? [GSData]) ?? [result]{
            let xs=data["x"] as? [Double] ?? []
            let cols=["truth","observed","sigma","fit","passFraction"].map{data[$0] as? [Double] ?? []}
            let radii=data["radius_m"] as? [Double] ?? []
            let los=data["channels"] as? [GSData] ?? []
            for (i,x) in xs.enumerated(){
                let r=data["R_m"] as? Double ?? (radii.indices.contains(i) ? radii[i]:nil)
                let extra=los.indices.contains(i) ? los[i]:[:]
                var cells=[instrument,r.map{String($0)} ?? "",String(x),unit]
                for col in cols {cells.append(col.indices.contains(i) ? String(col[i]):"")}
                for key in ["normal_deg","offset_m"] {cells.append((extra[key] as? Double).map{String($0)} ?? "")}
                cells.append(signal);lines.append(cells.joined(separator:","))
            }
        }
        saveData(Data((lines.joined(separator:"\n")+"\n").utf8),"Greatsage-"+instrument+".csv")
    }
    func report(){
        do{try saveNativeReport(lang:lang,lab:lab,id:instrument,params:params,baseline:reference,name:title)}
        catch{saveError()}
    }
}
