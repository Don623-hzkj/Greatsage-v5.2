import SwiftUI
import AppKit

private let gsGlyphs = [
    "ts":"sun.max", "ece":"waveform", "cxrs":"lines.measurement.horizontal",
    "bolo":"rays", "neutron":"atom", "sxr":"viewfinder",
    "fleet":"square.grid.2x2","invert":"arrow.triangle.2.circlepath.circle","device":"cube.transparent", "scan":"chart.xyaxis.line",
    "joint":"point.3.connected.trianglepath.dotted", "tomo":"circle.hexagongrid",
    "archive":"waveform.path.ecg.rectangle"
]
private extension AppLanguage {
    var library:String {t("Experiments","实验库","実験ライブラリ","실험 보관함")}
    var file:String {t("Open Experiment…","打开实验…","実験を開く…","실험 열기…")}
    var save:String {t("Save Experiment…","保存实验…","実験を保存…","실험 저장…")}
    var about:String {t("About Greatsage","关于 Greatsage","Greatsage について","Greatsage 정보")}
    var language:String {t("Language","语言","言語","언어")}
    var workspace:String {t("Workspace","工作区","ワークスペース","작업 영역")}
    var instruments:String {t("Diagnostics","合成诊断","合成診断","합성 진단")}
    var analysis:String {t("Analysis","分析","解析","분석")}
    func short(_ id:String)->String {
        switch id{
        case "ts":return t("Thomson","汤姆孙散射","トムソン散乱","톰슨 산란")
        case "ece":return t("ECE","电子回旋辐射","電子サイクロトロン放射","전자 사이클로트론 방출")
        case "cxrs":return t("CXRS","电荷交换光谱","荷電交換分光","전하 교환 분광")
        default:return word(id)
        }
    }
}
private struct LanguageList:View{
    @ObservedObject var studio:Studio
    var body:some View{
        ForEach(AppLanguage.allCases){l in
            Button {studio.chooseLanguage(l)} label:{
                if l==studio.lang {Label(l.title,systemImage:"checkmark")} else {Text(l.title)}
            }
        }
    }
}
private struct ExportItems:View{
    @ObservedObject var studio: Studio
    var body:some View{
        let t=studio.t
        Button(t("Diagnostic report","诊断报告","診断レポート","진단 보고서")+"  ·  PDF…"){studio.report()}.keyboardShortcut("p")
        Button(t("Channel data","通道数据","チャネルデータ","채널 데이터")+"  ·  CSV…"){studio.csv()}.keyboardShortcut("e",modifiers:[.command,.shift])
        Button(t("All six diagnostics","全部六类诊断","全 6 種の診断","전체 6종 진단")+"  ·  JSON…"){studio.exportAll()}
    }
}
private struct StudioCommands:Commands {
    @ObservedObject var studio: Studio
    var lang: AppLanguage {studio.lang}
    var ready:Bool {studio.sheet == nil && studio.pending == nil && studio.message == nil}
    var body: some Commands {
        CommandGroup(replacing:.appInfo){
            Button(lang.about){studio.sheet = .about}.disabled(!ready)
        }
        CommandGroup(replacing:.newItem) {
            Button(lang.file){studio.openFile()}.keyboardShortcut("o").disabled(!ready)
            Button(lang.library){studio.library()}.keyboardShortcut("l",modifiers:[.shift,.command]).disabled(!ready)
        }
        CommandGroup(replacing:.saveItem) {
            Button(lang.save){studio.sheet = .save}.keyboardShortcut("s").disabled(!ready || !studio.synthetic)
            Divider()
            ExportItems(studio:studio).disabled(!ready || !studio.synthetic || studio.working || studio.result.isEmpty)
        }
        CommandMenu(lang.workspace){
            ForEach(Array(swIDs.enumerated()),id:\.offset){i,id in
                Button(lang.heading(id)){studio.navigate(id)}.keyboardShortcut(KeyEquivalent(Character(String(i+1)))).disabled(!ready)
            }
            Divider()
            ForEach(["fleet","invert","device","scan","joint","tomo","archive"],id:\.self){id in
                Button(lang.heading(id)){studio.navigate(id)}.disabled(!ready)
            }
            Divider()
            Menu(lang.language){LanguageList(studio:studio)}.disabled(!ready)
        }
    }
}

private struct Navigator:View{
    @ObservedObject var studio: Studio
    @State private var hover:String?
    var lang:AppLanguage {studio.lang}
    let muted=Color(red:0.61,green:0.72,blue:0.81)
    func section(_ name:String,_ ids:[String])->some View {
        VStack(alignment:.leading,spacing:3){
            Text(name.uppercased()).tracking(1.2).font(.system(size:10.5,weight:.bold)).foregroundStyle(muted)
                .padding(.leading,12).padding(.bottom,5)
            ForEach(ids,id:\.self){ id in
                let active=studio.page==id
                Button{studio.navigate(id)}label:{
                    HStack(spacing:10){
                        Image(systemName:gsGlyphs[id] ?? "circle").font(.system(size:15,weight:.medium))
                            .foregroundStyle(active ? Color.white:Color(red:0.55,green:0.84,blue:0.85)).frame(width:19)
                        Text(swIDs.contains(id) ? lang.short(id):lang.heading(id))
                            .font(.system(size:13.5,weight:active ? .semibold:.medium)).lineLimit(1).minimumScaleFactor(0.78)
                        Spacer(minLength:0)
                    }.padding(.horizontal,11).frame(height:34)
                        .foregroundStyle(.white.opacity(active ? 1:0.92))
                        .background(active ? gsAccent:(hover==id ? Color.white.opacity(0.10):.clear),in:RoundedRectangle(cornerRadius:6))
                        .contentShape(Rectangle())
                }.buttonStyle(.plain).onHover{over in if over{hover=id}else if hover==id{hover=nil}}
                    .help(lang.heading(id))
            }
        }
    }
    var body:some View{
        VStack(alignment:.leading,spacing:0){
            Button{studio.sheet = .about}label:{
                HStack(spacing:10) {
                    Image(nsImage:studio.logo).resizable().interpolation(.high).frame(width:49,height:49)
                    VStack(alignment:.leading,spacing:3){
                        Text("Greatsage").font(.system(size:20,weight:.bold)).foregroundStyle(.white)
                        Text("NucZ-Tec  ·  核衷科技").font(.system(size:10,weight:.medium)).foregroundStyle(muted).fixedSize()
                    }
                }
            }.buttonStyle(.plain).help(lang.about).padding(.leading,4).padding(.bottom,20)
            VStack(alignment:.leading,spacing:16){
                section(lang.workspace,["fleet","invert","device","scan"])
                section("MAST-U  ·  "+lang.instruments,swIDs)
                section(lang.analysis,["joint","tomo","archive"])
            }
            Spacer(minLength:12)
            Rectangle().fill(Color.white.opacity(0.16)).frame(height:1)
            Menu{
                LanguageList(studio:studio)
            }label:{
                HStack(spacing:9){
                    Image(systemName:"globe").font(.system(size:15))
                    Text(lang.title).font(.system(size:13,weight:.medium))
                    Spacer()
                    Image(systemName:"chevron.up.chevron.down").font(.system(size:10,weight:.bold))
                }.padding(.horizontal,11).frame(height:33).foregroundStyle(.white).contentShape(Rectangle())
            }.menuIndicator(.hidden).menuStyle(.borderlessButton).tint(.white).help(lang.language).padding(.vertical,9)
            Button{studio.sheet = .about}label:{
                HStack{Text("Greatsage   6.0.0").font(.system(size:11,weight:.medium)).monospacedDigit();Spacer();Image(systemName:"info.circle")}
                    .foregroundStyle(muted).padding(.horizontal,11)
            }.buttonStyle(.plain).help(lang.about)
        }.padding(.horizontal,12).padding(.top,38).padding(.bottom,17).frame(width:208)
            .background(LinearGradient(colors:[gsInk,Color(red:0.052,green:0.117,blue:0.195)],startPoint:.top,endPoint:.bottom))
    }
}
private struct WorkspaceBar:View{
    @ObservedObject var studio: Studio
    var lang:AppLanguage{studio.lang}
    var t:(String,String,String,String)->String{lang.t}
    var sub:String {
        if studio.synthetic || studio.page=="device" {
            let ip=studio.params["ip"] ?? 607.5
            return "FreeGSNKE    /    "+gsNumber(ip,ip==607.5 ? 1:0)+" kA    /    "+t("Synthetic","合成数据","合成データ","합성 데이터")
        }
        switch studio.page{
        case "fleet":
            if studio.fleetCollection == .open21 {
                return "Open-21    ·    "+t("21 synthetic models · 63 layouts · 51-frame MHD","21 台参数化装置 · 63 套布局 · 51 帧 MHD 仿真","模擬 21 装置 · 63 配置 · 51 時点 MHD","모의 21대 장치 · 63 배치 · 51프레임 MHD")
            }
            return "T1    /    D6    ·    "+t("10 devices · 30 layouts · 51 frames","10 台虚拟装置 · 30 套布局 · 每套 51 帧","10 装置 · 30 配置 · 51 時点","장치 10대 · 배치 30개 · 51프레임")
        case "invert":
            return "MINERVA    ·    "+t("Unified Bayesian inversion across 21 synthetic + 10 T1 models","全装置贝叶斯逆向引擎 · 6 诊断联合 · 磁通 GP · 电流层析 · 智能布点","全装置ベイズ逆解析エンジン","전체 장치 베이지안 역해석 엔진")
        case "archive": return t("Archived simulations","已归档仿真数据","保存シミュレーション","저장된 시뮬레이션")
        case "joint": return t("Profile reconstruction","剖面重建","分布の再構成","분포 재구성")
        case "tomo":return t("Magnetic reconstruction","磁诊断重建","磁気診断の再構成","자기 진단 재구성")
        default:return t("Parameter study","工况比较","パラメータ解析","매개변수 연구")
        }
    }
    var body:some View{
        HStack(spacing:12){
            VStack(alignment:.leading,spacing:4){
                HStack(spacing:7){
                    Text(studio.synthetic ? studio.title:(["fleet","invert"].contains(studio.page) ? lang.heading(studio.page):(["scan","device"].contains(studio.page) ? lang.workspace:lang.analysis))).font(.system(size:15,weight:.semibold)).lineLimit(1)
                    if studio.synthetic && studio.isDirty{
                        Circle().fill(.orange).frame(width:7,height:7).help(t("Modified","未保存","未保存","변경됨"))
                    }
                    if studio.synthetic && studio.working {ProgressView().controlSize(.mini)}
                }
                Text(sub).lineLimit(1).font(.system(size:11,weight:.medium)).foregroundStyle(gsMuted)
            }
            Spacer()
            Button{studio.library()}label:{Label(lang.library,systemImage:"books.vertical")}.help("⇧⌘L")
            Button{studio.openFile()}label:{Image(systemName:"folder")}.help(lang.file+"   ⌘O")
            if studio.synthetic{
                Button{studio.sheet = .save}label:{Label(t("Save","保存","保存","저장"),systemImage:"square.and.arrow.down")}.help(lang.save+"   ⌘S")
                Divider().frame(height:22)
                Menu {ExportItems(studio:studio)}label:{
                    Label(t("Export","导出","書き出す","내보내기"),systemImage:"square.and.arrow.up")
                }.fixedSize().disabled(studio.working || studio.result.isEmpty)
            }
        }.controlSize(.large).foregroundStyle(gsInk).padding(.horizontal,19).frame(height:69).background(Color.white)
    }
}
private extension View{
    func showing(_ selected:Bool)->some View {
        self.opacity(selected ? 1:0).allowsHitTesting(selected).disabled(!selected).accessibilityHidden(!selected)
    }
}

private struct StudioWindow:View{
    @ObservedObject var studio:Studio
    var t:(String,String,String,String)->String{studio.t}
    func confirmation(_ row:GSRecord)->String {
        let label=row.name+" · "+studio.lang.heading(row.instrument)
        let legacy = (row.legacy ? t("Only the settings will be imported. Results will be recomputed. ","仅提取参数，结果将重新计算。","設定のみ読み込み、再計算します。","설정만 가져와 다시 계산합니다. "):"")
        let warning = t("The current settings will be replaced. Saved experiments are preserved.","将替换当前参数。实验库中的记录会保留。","現在の設定が置き換わります。保存済みの実験は保持されます。","현재 설정이 바뀝니다. 저장된 실험은 유지됩니다.")
        return label+"\n"+legacy+warning
    }
    var content:some View{
        ZStack {
            if studio.visited.contains("fleet") {
                FleetView(studio:studio).showing(studio.page=="fleet")
            }
            if studio.visited.contains("invert") {
                InversionView(studio:studio).showing(studio.page=="invert")
            }
            if studio.synthetic {Diagnostics(studio:studio)}
            if studio.page=="device" {DeviceView(lang:studio.lang,lib:studio.lib,ip:studio.params["ip"] ?? 607.5).padding(17).foregroundStyle(gsInk)}
            if studio.visited.contains("scan") {
                SweepView(lang:studio.lang,lab:studio.lab,currentID:studio.instrument,params:studio.params,apply:studio.apply).showing(studio.page=="scan")
            }
            if studio.visited.contains("joint"){
                JointView(lang:studio.lang,lab:studio.lab,linked:studio.linked).id(studio.linkCounter).showing(studio.page=="joint")
            }
            if studio.visited.contains("tomo"){
                TomographyView(lang:studio.lang,lab:studio.lab).showing(studio.page=="tomo")
            }
            if studio.visited.contains("archive"){
                ArchiveView(lang:studio.lang,lab:studio.lab).showing(studio.page=="archive")
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity).background(gsPaper)
    }
    var body:some View{
        HStack(spacing:0){
            Navigator(studio:studio)
            VStack(spacing:0){
                WorkspaceBar(studio:studio)
                Rectangle().fill(gsRule).frame(height:1)
                content
            }
        }.ignoresSafeArea(.container,edges:.top)
            .frame(minWidth:1140,minHeight:730).background(gsPaper)
            .sheet(item:$studio.sheet){panel in StudioPanel(studio:studio,panel:panel)}
            .alert("Greatsage",isPresented:Binding(get:{studio.message != nil},set:{if !$0{studio.message=nil}})) {
                Button(t("OK","好","閉じる","확인")){studio.message=nil}
            }message:{Text(studio.message ?? "")}
            .alert(t("Load experiment?","载入实验？","実験を開きますか？","실험을 불러올까요?"),isPresented:Binding(get:{studio.pending != nil},set:{if !$0{studio.pending=nil}}),presenting:studio.pending){row in
                Button(t("Load","载入","開く","열기")){studio.load(row)}
                Button(t("Cancel","取消","キャンセル","취소"),role:.cancel){studio.pending=nil}
            }message:{row in
                Text(confirmation(row))
            }
            .environment(\.locale,Locale(identifier:studio.lang.code))
            .preferredColorScheme(.light).tint(gsAccent)
            .onAppear{
                #if GS_CAPTURE
                if studio.preview {captureStudio(studio)}
                #endif
            }
    }
}

@MainActor private final class StudioDelegate:NSObject,NSApplicationDelegate{
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        if ProcessInfo.processInfo.environment["GS_PREVIEW"]==nil {NSApp.activate(ignoringOtherApps:true)}
    }
}

@main struct GreatsageApp:App {
    @NSApplicationDelegateAdaptor(StudioDelegate.self) private var delegate
    @StateObject private var studio:Studio
    init(){
        do{
            let ready=try Studio()
            _studio=StateObject(wrappedValue:ready)
        }catch{
            let panel=NSAlert()
            panel.messageText="Greatsage"
            panel.informativeText="Unable to load model resources. 请检查应用资源。\n"+error.localizedDescription
            panel.runModal()
            exit(EXIT_FAILURE)
        }
    }
    var body:some Scene{
        Window("Greatsage",id:"studio"){StudioWindow(studio:studio)}
            .windowStyle(.hiddenTitleBar).defaultSize(width:1380,height:880).windowResizability(.contentMinSize)
            .commands{StudioCommands(studio:studio)}
    }
}
