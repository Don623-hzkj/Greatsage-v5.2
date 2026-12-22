// Run from native/. Uses the bundled model library via the production NativeEngine.
// swiftc -swift-version 5 -target arm64-apple-macosx14.0 -parse-as-library Sources/{Engine,SweepView,NativeReport}.swift Tests/Regression.swift -o /tmp/gs-regression
// /tmp/gs-regression /path/to/Resources [../examples/baseline.json]
import Foundation
import AppKit
import PDFKit

@main
private enum NativeRegression {
    static func check(_ ok: @autoclosure () -> Bool, _ why: String) throws {
        if !ok() { throw GSFailure(why) }
    }

    static func cast<T>(_ value: Any?, _ path: String) throws -> T {
        guard let result = value as? T else { throw GSFailure("Missing or invalid \(path)") }
        return result
    }

    static func num(_ value: Any?, _ path: String) throws -> Double {
        let n: NSNumber = try cast(value, path)
        try check(CFGetTypeID(n) != CFBooleanGetTypeID() && n.doubleValue.isFinite, path)
        return n.doubleValue
    }

    static func near(_ value: Any?, _ expected: Double, _ path: String) throws {
        let x = try num(value, path)
        try check(abs(x - expected) < 1e-8, "\(path) expected \(expected), got \(x)")
    }

    static func numbers(_ value: Any?, _ path: String, _ count: Int? = nil) throws -> [Double] {
        let a: [Double] = try cast(value, path)
        try check(!a.isEmpty && (count == nil || a.count == count) && a.allSatisfy(\.isFinite), path)
        return a
    }

    static func rejected(_ reason: String, _ body: () throws -> Void) throws {
        do { try body() } catch { return }
        throw GSFailure("Unexpected success: " + reason)
    }

    static func testRecords(_ lab: NativeEngine, _ initial: GSParams, _ fixture: String?) throws {
        // UTF-8, line feeds, and non-BMP scalars exercise the native TextEncoder adapter.
        var item: GSData = ["id":"ts", "name":"Greatsage · 核衷 · 日本語 · 한국어", "notes":"A\nB 🔬", "params":initial]
        if let fixture {
            let text = try String(contentsOfFile:fixture, encoding:.utf8)
            let original: GSData = try cast(JSONSerialization.jsonObject(with:Data(text.utf8)), "fixture")
            let parsed = try lab.call("parse", ["text":"\u{feff}" + text])
            try check(parsed["legacy"] as? Bool == false && parsed["version"] as? Int == 4, "fixture version")
            for key in ["checksum","id","name","notes","revision","fingerprint","key"] {
                try check(parsed[key] as? String == original[key] as? String, "fixture " + key)
            }
            try check(parsed["params"] as? GSParams == original["params"] as? GSParams, "fixture params")
            print("PASS v4 import", URL(fileURLWithPath:fixture).lastPathComponent)
        }
        var keys = Set<String>()
        for id in swIDs {
            item["id"] = id
            let encoded = try lab.bytes("record", item)
            let record = try lab.call("parse", ["text":String(decoding:encoded, as:UTF8.self)])
            let key: String = try cast(record["key"], "record key")
            try check(key.count == 32 && keys.insert(key).inserted, "duplicate or invalid experiment key")
            try check(record["id"] as? String == id && record["params"] as? GSParams == initial, "record round trip")
            try check(record["name"] as? String == item["name"] as? String && record["notes"] as? String == item["notes"] as? String, "Unicode metadata")
            try check(record["fingerprint"] as? String == lab.bundle["fingerprint"] as? String, "fingerprint")
            var edited: GSData = try cast(JSONSerialization.jsonObject(with: encoded), "stored record")
            edited["name"] = "tampered"
            let text = String(decoding:try JSONSerialization.data(withJSONObject:edited), as:UTF8.self)
            try rejected("edited record") { _ = try lab.call("parse", ["text":text]) }
        }
        try rejected("truncated JSON") { _ = try lab.call("parse", ["text":"{"]) }
        item["params"] = initial.merging(["ip":602]) { _,new in new }
        try rejected("unknown equilibrium") { _ = try lab.call("record", item) }
        print("PASS six record round trips, distinct keys, UTF-8, rejected invalid data")
    }

    static func testDiagnostics(_ lab: NativeEngine, _ initial: GSParams) throws {
        try check(Set(swIDs) == Set(["ts","ece","cxrs","neutron","sxr","bolo"]), "diagnostic inventory")
        let lib: GSData = try cast(lab.bundle["lib"], "library")
        let grid: GSData = try cast(lib["spatial"], "grid")
        let nr = try numbers(grid["r"], "radius").count, nz = try numbers(grid["z"], "height").count
        let currents = try numbers(lib["ip"], "equilibria", 5) + [num(lib["truth_ip"],"test equilibrium")]
        var tested = 0
        for ip in currents {
            var params = initial
            params["ip"] = ip
            for id in swIDs {
                let args: GSData = ["id":id, "params":params]
                let result = try lab.call("signal", args)
                let brief = try lab.call("metrics", args)
                let metrics: [GSData] = try cast(result["metrics"], id + " metrics")
                let summary: [GSData] = try cast(brief["metrics"], id + " summary")
                try check(!metrics.isEmpty && summary.count == metrics.count, id + " metric count")
                for (m, b) in zip(metrics, summary) {
                    let key: String = try cast(m["label"], id + " metric label")
                    let v = try num(m["value"], key)
                    try check(b["label"] as? String == key, id + " metric order")
                    try near(b["value"], v, id + " " + key)
                }
                let x = try numbers(result["x"], id + " x")
                try check(zip(x, x.dropFirst()).allSatisfy { $0 < $1 }, id + " x order")
                for field in ["truth", "fit", "observed", "sigma"] {
                    let a = try numbers(result[field], id + " " + field, x.count)
                    if field == "sigma" { try check(a.allSatisfy { $0 >= 0 }, id + " negative uncertainty") }
                }
                if let maps = result["maps"] as? [GSData] {
                    try check(!maps.isEmpty, id + " maps")
                    for m in maps { _ = try numbers(m["values"], id + " image", nr*nz) }
                } else { _ = try numbers(result["field"], id + " field", nr*nz) }
                tested += 1
            }
        }
        let export = try lab.bytes("export", ["id":"ts","params":initial])
        let imported = try lab.call("parse", ["text":String(decoding:export, as:UTF8.self)])
        try check(imported["legacy"] as? Bool == true && imported["params"] as? GSParams == initial, "six-diagnostic data import")
        print("PASS",tested,"signals and metric summaries, finite arrays, six-diagnostic export/import")
    }

    static func testInference(_ lab: NativeEngine, _ initial: GSParams) throws {
        let mask = (0..<22).map{![5,9,15,21].contains($0)}
        var settings = initial
        settings["gain"]=1.08
        settings["offset"]=0.32
        for linked in [false,true] {
            let args: GSData = ["used":mask,"calibrate":true,linked ? "linked":"settings":linked ? initial:settings]
            let output = try lab.call("joint",args)
            let fit: GSData = try cast(output["fit"],"joint fit")
            let current: GSData = try cast(fit["ip"],"posterior current")
            try near(current["mean"],linked ? 611.4751878311955 : 611.6823327588811,"joint current")
            let rows: [GSData] = try cast(output["input"],"channel input")
            let predictions: [GSData] = try cast(fit["prediction"],"channel prediction")
            try check(rows.count == 22 && predictions.count == 22,"joint channel count")
            for row in predictions { for key in ["value","sd","z"] { _ = try num(row[key],"prediction "+key) } }
        }
        let t: GSData = try cast(lab.bundle["tomography"],"tomography input")
        let modes: [String:GSData] = try cast(t["modes"],"tomography masks")
        let channels: [GSData] = try cast(t["channels"],"tomography channels")
        let readings = try channels.map{try num($0["obs"],"magnetic observation")}
        for (key,error) in [("pickup",0.25643681043605343),("flux",0.24628065829839688),("joint",0.1594971022457469)] {
            let used:[Bool] = try cast(modes[key]?["used"],key)
            let output = try lab.call("tomo",["used":used,"values":readings,"scale":1])
            let result:GSData = try cast(output["result"],"tomography")
            try near(result["nrmse"],error,key+" NRMSE")
        }
        let prior = try lab.call("tomo",["used":channels.map{_ in false},"values":readings,"scale":1])
        let result:GSData = try cast(prior["result"],"prior")
        try check(prior["priorOnly"] as? Bool == true && result["nrmse"] is NSNull,"prior-only error")
        print("PASS joint inference with synthetic and TS inputs, tomography masks and prior-only mode")
    }

    static func testArchive(_ lab: NativeEngine) throws {
        let devices:[String:GSData] = try cast(lab.bundle["t1"],"T1 archive")
        try check(devices.count == 10,"T1 device count")
        var missing=0, passed=0, traces=0
        for (name,d) in devices {
            let ms = try numbers(d["ms"],name + " ms",51)
            try check(ms == (0..<51).map{ Double(4*$0) },name + " sample interval")
            _ = try numbers(d["frames"],name + " frames",51)
            _ = try numbers(d["axis_cm"],name + " axis",51)
            let variants:[String] = try cast(d["variant"],name+" variants")
            let residual:[Any] = try cast(d["residual"],name+" residuals")
            try check(variants.count==51 && residual.count==51,name+" frame metadata")
            for v in residual {
                if v is NSNull { missing += 1 }
                else if try num(v,name+" residual") <= 1e-6 { passed += 1 }
            }
            for kind in ["pickup","floop"] {
                let names:[String] = try cast(d[kind+"_names"],name+" names")
                let pos:[[Double]] = try cast(d[kind+"_pos"],name+" positions")
                let values:[[Double]] = try cast(d[kind],name+" observations")
                try check(!names.isEmpty && names.count==pos.count && names.count==values.count,name+" geometry")
                for i in names.indices {
                    _ = try numbers(pos[i],name+" "+names[i]+" position",2)
                    _ = try numbers(values[i],name+" "+names[i],51)
                    traces += 1
                }
            }
        }
        try check(passed==379 && missing==131 && traces==341,"T1 aggregate counts")
        print("PASS 10 T1 devices, 341 traces, 510 frames, 379 recorded passing residuals and 131 missing")
    }

    @MainActor static func testReports(_ lab:NativeEngine,_ initial:GSParams) throws {
        var baseline=initial
        baseline["te0"]=2.2
        let languages:[AppLanguage]=[.en,.zh,.ja,.ko]
        for (i,lang) in languages.enumerated() {
            let pdf=try nativeReportData(lang:lang, lab:lab, id:["ts","ece","neutron","sxr"][i], params:initial, baseline:i%2==0 ? baseline:nil, name:"Native Regression")
            guard let document=PDFDocument(data:pdf), document.pageCount==2,
                  let first=document.page(at:0)?.string,let second=document.page(at:1)?.string else {
                throw GSFailure("Unreadable two-page report " + lang.rawValue)
            }
            let title=lang.t("Synthetic diagnostic report","合成诊断实验报告","合成診断レポート","합성 진단 보고서")
            let inputs=lang.t("Inputs and model limits","输入与模型边界","入力とモデルの限界","입력 및 모델 한계")
            func clean(_ text:String)->String { String(text.precomposedStringWithCanonicalMapping.filter{!$0.isWhitespace}) }
            try check(clean(first).contains(clean(title)) && clean(second).contains(clean(inputs)), "Localized report headers "+lang.rawValue)
            try check(first.contains("Greatsage") && second.contains("SHA-256"),"Report metadata "+lang.rawValue)
            print("PASS PDF",lang.rawValue,"2 pages",pdf.count,"bytes")
        }
    }

    @MainActor static func main() {
        do {
            let args=CommandLine.arguments
            try check((2...3).contains(args.count),"Usage: regression <resource directory> [experiment.json]")
            let lab=try NativeEngine(root:URL(fileURLWithPath:args[1],isDirectory:true))
            let initial:GSParams=try cast(lab.call("initial",[:]),"initial parameters")
            try testRecords(lab,initial,args.count==3 ? args[2]:nil)
            try testDiagnostics(lab,initial)
            try testInference(lab,initial)
            try testArchive(lab)
            try testReports(lab,initial)
            print("PASS Greatsage native regression")
        } catch {
            FileHandle.standardError.write(Data(("FAIL "+error.localizedDescription+"\n").utf8))
            exit(EXIT_FAILURE)
        }
    }
}
