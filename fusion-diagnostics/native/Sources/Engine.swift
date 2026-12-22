import Foundation
import JavaScriptCore

enum AppLanguage:String, CaseIterable, Identifiable {
    case en, zh, ja, ko
    var id:String {rawValue}
    var title:String {switch self {case .en:return "English";case .zh:return "简体中文";case .ja:return "日本語";case .ko:return "한국어"}}
    var code:String { self == .zh ? "zh-Hans" : rawValue }
    func t(_ en:String,_ zh:String,_ ja:String,_ ko:String)->String {
        switch self {case .en:return en;case .zh:return zh;case .ja:return ja;case .ko:return ko}
    }
    func word(_ key:String)->String {
        guard let names=swNames[key] else {
            if key == "视线数" {return t("Sightlines","视线数","視線数","시선 수")}
            return key
        }
        let w=names.components(separatedBy:"|")
        return w.count == 4 ? t(w[0],w[1],w[2],w[3]):key
    }
}
typealias GSData = [String:Any]
typealias GSParams = [String:Double]
struct GSFailure: LocalizedError {
    let reason:String
    init(_ reason:String){self.reason=reason}
    var errorDescription:String?{reason}
}

final class NativeEngine: @unchecked Sendable {
    let bundle:GSData
    private let queue=DispatchQueue(label:"com.nucztec.greatsage.models",qos:.userInitiated)
    private var context:JSContext!
    init(root:URL) throws {
        let data=try Data(contentsOf:root.appendingPathComponent("equilibria.json"))
        guard let b=try JSONSerialization.jsonObject(with:data) as? GSData,
              let str=String(data:data,encoding:.utf8) else{throw GSFailure("Bad model library")}
        bundle=b
        let source=try String(contentsOf:root.appendingPathComponent("models.js"),encoding:.utf8)
        try queue.sync {
            guard let ctx=JSContext() else {throw GSFailure("Unable to initialize JavaScriptCore")}
            ctx.setObject(str,forKeyedSubscript:"gsBundle" as NSString)
            ctx.evaluateScript(source)
            if let ex=ctx.exception {throw GSFailure(ex.toString())}
            self.context=ctx
        }
    }
    func bytes(_ op:String,_ args:GSData) throws ->Data {
        let payload=try JSONSerialization.data(withJSONObject:args,options:[.withoutEscapingSlashes])
        return try queue.sync {
            try autoreleasepool {
                let json=String(decoding:payload,as:UTF8.self)
                context.exception=nil
                let result=context.objectForKeyedSubscript("nativeCall")?.call(withArguments:[op,json,UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"")])
                if let error=context.exception {throw GSFailure(error.toString())}
                guard let value=result, value.isString,let s=value.toString() else {throw GSFailure("Missing calculation result")}
                return Data(s.utf8)
            }
        }
    }
    func call(_ op:String,_ args:GSData) throws -> GSData {
        let data=try bytes(op,args)
        guard let row=try JSONSerialization.jsonObject(with:data) as? GSData else{throw GSFailure("Invalid calculation")}
        return row
    }
}
