import SwiftUI
import AppKit

struct StudioPanel: View {
    @ObservedObject var studio: Studio
    let panel: GSPanel
    @State private var title = ""
    @State private var notes = ""
    @State private var exportCopy = false
    @State private var query = ""
    @State private var issue: String?
    @State private var replacement: GSRecord?
    @FocusState private var focus: Bool

    private var t: (String,String,String,String)->String { studio.t }
    private var lang: AppLanguage { studio.lang }
    private var trimmed: String { title.trimmingCharacters(in:.whitespacesAndNewlines) }
    private var valid: Bool { !trimmed.isEmpty && trimmed.utf16.count <= 80 && notes.utf16.count <= 2000 }
    private var filtered: [GSRecord] {
        let q = query.trimmingCharacters(in:.whitespacesAndNewlines)
        return studio.records.filter { row in
            q.isEmpty || [row.name,row.notes,row.instrument,lang.heading(row.instrument),row.created,row.id]
                .contains { $0.localizedCaseInsensitiveContains(q) }
        }
    }
    private var heading: String {
        switch panel {
        case .save: return t("Save experiment","保存实验","実験を保存","실험 저장")
        case .library: return t("Experiment library","实验存档库","実験ライブラリ","실험 보관함")
        case .about: return t("About Greatsage","关于 Greatsage","Greatsage について","Greatsage 정보")
        }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Text(heading).font(.system(size:20,weight:.semibold))
                Spacer()
                if panel == .library {
                    Button { issue=nil; studio.reloadLibrary() } label: {
                        Label(t("Refresh","刷新","更新","새로 고침"),systemImage:"arrow.clockwise")
                    }
                }
            }
            switch panel {
            case .save: saveForm
            case .library: library
            case .about: about
            }
            if let issue {
                Label(issue,systemImage:"exclamationmark.triangle.fill")
                    .font(.callout).foregroundStyle(Color(red:0.65,green:0.31,blue:0.05)).fixedSize(horizontal:false,vertical:true)
            }
            Divider()
            HStack {
                if panel == .library {
                    Button { reveal() } label: {
                        Label(t("Show in Finder","在 Finder 中显示","Finder で表示","Finder에서 보기"),systemImage:"folder")
                    }
                }
                Spacer()
                Button(panel == .save ? t("Cancel","取消","キャンセル","취소") : t("Done","完成","完了","완료")) {
                    studio.sheet=nil
                }.keyboardShortcut(.cancelAction)
                if panel == .save {
                    Button(t("Save","保存","保存","저장")) { save() }
                        .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction).disabled(!valid)
                }
            }
        }
        .padding(22).frame(width:panel == .library ? 710:555)
        .foregroundStyle(gsInk).tint(gsAccent).background(gsPaper)
        .onAppear {
            if panel == .save {
                title=studio.name.isEmpty ? lang.heading(studio.instrument)+" · "+gsNumber(studio.params["ip"] ?? 607.5,1)+" kA":studio.name
                notes=studio.notes
            }
            focus=panel != .about
        }
        .alert(t("Replace unsaved settings?","替换未保存的设置？","未保存の設定を置き換えますか？","저장하지 않은 설정을 바꾸시겠습니까?"),
               isPresented:Binding(get:{replacement != nil},set:{if !$0 {replacement=nil}}),presenting:replacement) { row in
            Button(t("Open","打开","開く","열기")){studio.load(row)}
            Button(t("Cancel","取消","キャンセル","취소"),role:.cancel){}
        } message: {row in Text(row.name)}
    }

    private func details(_ p:GSParams)->String {
        "Iₚ  "+gsNumber(p["ip"] ?? .nan,1)+" kA     Tₑ  "+gsNumber(p["te0"] ?? .nan)+" keV     Tᵢ  "+gsNumber(p["ti0"] ?? .nan)+" keV"
    }
    private func save() {
        guard valid else {return}
        do {
            try studio.archive(title:trimmed,comment:notes,export:exportCopy)
        } catch is GSFailure {
            issue=t("Check the name, notes and parameter ranges. No experiment was saved.","保存失败，请检查名称、备注中的特殊字符及参数范围。","名前、メモの特殊文字とパラメータ範囲を確認してください。","이름과 메모의 특수 문자 및 매개변수 범위를 확인하세요.")
        } catch {
            issue=t("Cannot write to the library. Check available space and folder permissions.","无法写入存档库，请检查磁盘空间和文件夹权限。","保存できません。空き容量とフォルダの権限を確認してください。","저장할 수 없습니다. 남은 공간과 폴더 권한을 확인하세요.")
        }
    }
    private var saveForm: some View {
        VStack(alignment:.leading,spacing:13) {
            Text(lang.heading(studio.instrument)).font(.headline).foregroundStyle(gsAccent)
            Text(details(studio.params)).monospacedDigit().foregroundStyle(gsMuted)
            Divider()
            fieldLabel(t("Name","名称","名前","이름"),trimmed.utf16.count,80)
            TextField(t("Experiment name","实验名称","実験名","실험 이름"),text:$title)
                .textFieldStyle(.roundedBorder).focused($focus)
            fieldLabel(t("Notes","备注","メモ","메모"),notes.utf16.count,2000)
            TextEditor(text:$notes).font(.body).padding(5).frame(height:92)
                .overlay(RoundedRectangle(cornerRadius:5).stroke(gsRule))
            Toggle(t("Export a JSON copy after saving","保存后另存一份 JSON 文件","保存後に JSON コピーを書き出す","저장 후 JSON 사본 내보내기"),isOn:$exportCopy)
            Text(t("A new local snapshot stores the inputs and seed. Opening it recalculates the signals.","新存档将参数和随机种子保存在本机。打开时重新计算信号。","入力と乱数シードを新しい記録として保存し、開くと信号を再計算します。","입력값과 시드를 새 기록으로 로컬에 저장하고 열 때 신호를 다시 계산합니다."))
                .font(.caption).foregroundStyle(gsMuted).fixedSize(horizontal:false,vertical:true)
        }.gsCard()
    }
    private func fieldLabel(_ label:String,_ count:Int,_ limit:Int)->some View {
        HStack {
            Text(label).font(.headline)
            Spacer()
            Text("\(count) / \(limit)").font(.caption).foregroundStyle(count>limit ? Color.red:gsMuted)
        }
    }
    private func reveal() {
        guard NSWorkspace.shared.open(studio.root) else {
            issue=t("Could not open the local folder.","无法打开本地存档目录。","保存先を開けません。","저장 폴더를 열 수 없습니다.")
            return
        }
        issue=nil
    }
    private var library:some View {
        let matches=filtered
        return VStack(alignment:.leading,spacing:10){
            HStack {
                Image(systemName:"magnifyingglass").foregroundStyle(gsMuted)
                TextField(t("Search by name, diagnostic or notes","搜索名称、诊断或备注","名前、診断、メモで検索","이름, 진단 또는 메모 검색"),text:$query).textFieldStyle(.plain).focused($focus)
                if !query.isEmpty {Button{query=""}label:{Image(systemName:"xmark.circle.fill")}.buttonStyle(.plain)}
                Text("\(matches.count) / \(studio.records.count)").monospacedDigit().foregroundStyle(gsMuted)
            }.gsCard(10)
            if studio.unreadable>0 {
                Label(t("Unreadable or incompatible files","未能读取或版本不兼容的文件","読めない、または非対応のファイル","읽을 수 없거나 호환되지 않는 파일")+" · \(studio.unreadable)",systemImage:"exclamationmark.triangle")
                    .font(.caption).foregroundStyle(gsMuted)
            }
            Group {
                if matches.isEmpty {
                    VStack(spacing:10) {
                        Image(systemName:studio.records.isEmpty ? "archivebox":"magnifyingglass").font(.system(size:28)).foregroundStyle(gsAccent)
                        Text(studio.records.isEmpty ? t("No saved experiments yet","尚无实验存档","保存した実験はありません","저장한 실험이 없습니다") : t("No matches","没有匹配的实验","一致する実験はありません","검색 결과가 없습니다")).font(.headline)
                        Text(studio.records.isEmpty ? t("Save a diagnostic to revisit its inputs here.","保存诊断实验后，可在此重新载入参数。","診断を保存すると入力を再利用できます。","진단을 저장하면 입력값을 다시 불러올 수 있습니다.") : t("Try another search.","请尝试其他关键词。","別の語句で検索してください。","다른 검색어를 사용하세요.")).foregroundStyle(gsMuted)
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing:8) {
                            ForEach(matches.indices,id:\.self){j in row(matches[j])}
                        }.padding(.trailing,4)
                    }
                }
            }.frame(height:315)
            Text(t("Pin a baseline from the same diagnostic","可将同类诊断的存档固定为对照","同じ診断の記録を基準にできます","같은 진단의 기록을 기준으로 고정할 수 있습니다")+" · "+lang.heading(studio.instrument))
                .font(.caption).foregroundStyle(gsMuted)
        }
    }
    private func row(_ item:GSRecord)->some View {
        let compatible=item.instrument==studio.instrument
        let date=String(item.created.prefix(16)).replacingOccurrences(of:"T",with:" ")
        return HStack(spacing:12){
            VStack(alignment:.leading,spacing:5){
                Text(item.name).font(.headline).lineLimit(1).help(item.name)
                HStack {
                    Text(lang.word(item.instrument)).foregroundStyle(gsAccent).fontWeight(.medium)
                    if !date.isEmpty {Text(date+" UTC").foregroundStyle(gsMuted)}
                }.font(.caption)
                Text(details(item.settings)).font(.caption).monospacedDigit()
                if !item.notes.isEmpty {Text(item.notes).lineLimit(2).foregroundStyle(gsMuted).font(.caption).help(item.notes)}
            }.frame(maxWidth:.infinity,alignment:.leading)
            Button {
                guard compatible else{return}
                studio.reference=item.settings
                if studio.page != studio.instrument {studio.navigate(studio.instrument)}
                studio.compute()
                studio.sheet=nil
            }label:{
                Label(t("Pin baseline","固定对照","基準を固定","기준 고정"),systemImage:"pin")
            }.disabled(!compatible)
            Button(t("Open","打开","開く","열기")){
                if studio.isDirty && studio.params != item.settings {replacement=item}
                else {studio.load(item)}
            }.buttonStyle(.borderedProminent)
        }.gsCard(13)
    }
    private var about:some View {
        let version=Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "—"
        let build=Bundle.main.object(forInfoDictionaryKey:"CFBundleVersion") as? String ?? "—"
        return VStack(alignment:.leading,spacing:14){
            HStack(spacing:16){
                Image(nsImage:studio.logo).resizable().scaledToFit().frame(width:86,height:86)
                VStack(alignment:.leading,spacing:5){
                    Text("Greatsage").font(.system(size:27,weight:.bold,design:.rounded))
                    Text("核衷科技  ·  NucZ-Tec").foregroundStyle(gsAccent).bold()
                    Text("macOS  ·  \(version)  (\(build))").font(.caption).foregroundStyle(gsMuted).textSelection(.enabled)
                }
            }
            Divider()
            Text(t("Fusion diagnostics workbench","聚变诊断实验台","核融合診断ワークベンチ","핵융합 진단 워크벤치")).font(.headline)
            Text(t("Six synthetic diagnostics use precomputed FreeGSNKE equilibria and prescribed profiles. Calculations run locally.","六类合成诊断采用预计算的 FreeGSNKE 平衡和给定的等离子体剖面，在本机运行。","事前計算した FreeGSNKE 平衡と指定した分布を用い、6 種の合成診断をローカルで計算します。","미리 계산한 FreeGSNKE 평형과 지정한 분포로 여섯 가지 합성 진단을 로컬에서 계산합니다."))
            Text(t("Research prototype. Instrument responses are idealized. Results have not been validated against experimental discharges.","研究原型采用简化的仪器响应。结果尚未用实验放电验证。","研究用の試作版です。機器応答は理想化され、実験放電による検証は未実施です。","연구용 시제품입니다. 계측기 응답은 이상화되었으며 실제 방전으로 검증되지 않았습니다."))
                .foregroundStyle(gsMuted)
            Text(lang.limits(studio.instrument)).font(.callout).foregroundStyle(gsMuted)
            Divider()
            Text(t("Model and data fingerprint","模型与数据指纹","モデルとデータの識別子","모델 및 데이터 지문")+" · SHA-256").font(.caption.bold())
            Text(studio.lab.bundle["fingerprint"] as? String ?? "—").font(.system(size:11,design:.monospaced)).lineLimit(1).minimumScaleFactor(0.8).textSelection(.enabled)
        }.frame(maxWidth:.infinity,alignment:.leading).fixedSize(horizontal:false,vertical:true).gsCard()
    }
}
