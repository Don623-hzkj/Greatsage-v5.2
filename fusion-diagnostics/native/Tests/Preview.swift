#if GS_CAPTURE
import AppKit
import SceneKit

// Debug builds only. Capture the app's own view hierarchy without screen access.
@MainActor
private func previewWindow() -> NSWindow? {
    func usable(_ w: NSWindow) -> Bool {
        w.contentView != nil && w.frame.width >= 600 && w.frame.height >= 400
    }
    if let w = NSApp.keyWindow, usable(w) { return w }
    if let w = NSApp.windows.first(where: { $0.isVisible && usable($0) }) { return w }
    if let w = NSApp.windows.first(where: usable) {
        w.orderBack(nil)
        return w
    }
    return nil
}

@MainActor
private func previewPNG(_ window: NSWindow) throws -> Data {
    guard let content = window.contentView else { throw CocoaError(.fileReadUnknown) }
    window.displayIfNeeded()
    content.layoutSubtreeIfNeeded()
    let root = content.superview ?? content
    let bounds = root.bounds

    // NSView.cacheDisplay omits Metal-backed surfaces. Insert the rendered
    // SceneKit frame just above each surface, below SwiftUI's floating controls.
    var replacements: [NSImageView] = []
    defer { replacements.forEach { $0.removeFromSuperview() } }
    func installSnapshots(_ view: NSView) {
        guard !view.isHidden, view.alphaValue > 0 else { return }
        if let scene = view as? SCNView, let parent = scene.superview,
           !scene.visibleRect.isEmpty, scene.scene != nil {
            let still = NSImageView(frame: scene.frame)
            still.imageScaling = .scaleAxesIndependently
            still.image = scene.snapshot()
            still.wantsLayer = true
            still.layer?.cornerRadius = 9
            still.layer?.masksToBounds = true
            parent.addSubview(still, positioned: .above, relativeTo: scene)
            replacements.append(still)
        } else {
            for child in view.subviews { installSnapshots(child) }
        }
    }
    installSnapshots(content)
    guard let bitmap = root.bitmapImageRepForCachingDisplay(in: bounds) else {
        throw CocoaError(.fileWriteUnknown)
    }
    root.cacheDisplay(in: bounds, to: bitmap)
    guard let png = bitmap.representation(using: .png, properties: [:]) else {
        throw CocoaError(.fileWriteUnknown)
    }
    return png
}

@MainActor
func captureStudio(_ studio: Studio) {
    let env = ProcessInfo.processInfo.environment
    guard let output = env["GS_PREVIEW"], !output.isEmpty else { return }
    Task { @MainActor in
        do {
            // onAppear may precede makeKeyAndOrderFront by one run-loop turn.
            for _ in 0..<30 {
                if previewWindow() != nil { break }
                try await Task.sleep(nanoseconds: 50_000_000)
            }
            guard let window = previewWindow() else { throw CocoaError(.fileReadUnknown) }
            if let value = env["GS_SIZE"] {
                let parts = value.lowercased().split(separator:"x", omittingEmptySubsequences:false)
                guard parts.count == 2, let width = Int(parts[0]), let height = Int(parts[1]),
                      (1...8192).contains(width), (1...8192).contains(height) else {
                    throw POSIXError(.EINVAL)
                }
                var frame = window.frame
                frame.origin.y = frame.maxY - CGFloat(height)
                frame.size = NSSize(width:CGFloat(width), height:CGFloat(height))
                window.setFrame(frame, display:true, animate:false)
            }
            if env["GS_FLOW"]=="1" { try await exerciseStudio(studio) }
            let waitNs = UInt64((Int(env["GS_WAIT_MS"] ?? "") ?? 2500)) * 1_000_000
            try await Task.sleep(nanoseconds: waitNs)
            let image = try previewPNG(window)
            let file = URL(fileURLWithPath:output)
            try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
            try image.write(to:file, options:.atomic)
            if env["GS_REPORT"]=="1" && studio.synthetic {
                let pdf=try nativeReportData(lang:studio.lang,lab:studio.lab,id:studio.instrument,params:studio.params,baseline:studio.reference,name:studio.title)
                try pdf.write(to:file.deletingPathExtension().appendingPathExtension("pdf"),options:.atomic)
            }
            exit(EXIT_SUCCESS)
        } catch {
            FileHandle.standardError.write(Data("Greatsage capture failed (GS_PREVIEW / GS_SIZE): \(error)\n".utf8))
            exit(EXIT_FAILURE)
        }
    }
}
#endif

#if GS_CAPTURE
// Drive the running SwiftUI state machine using a disposable Application Support root.
@MainActor private func exerciseStudio(_ studio:Studio) async throws {
    guard studio.preview, studio.root.path.hasPrefix(FileManager.default.temporaryDirectory.path) else{throw GSFailure("Not in test library")}
    let sandbox=studio.root.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    guard UUID(uuidString:sandbox.lastPathComponent) != nil else{throw GSFailure("Unexpected folder")}
    defer {try? FileManager.default.removeItem(at:sandbox)}
    func require(_ ok:Bool,_ error:String) throws { if !ok{throw GSFailure(error)} }
    func settled() async throws {
        for _ in 0..<250 {
            try await Task.sleep(nanoseconds:20_000_000)
            if !studio.working {break}
        }
        try require(!studio.working && studio.message==nil && !studio.result.isEmpty,"Model failed to settle")
    }
    studio.set("seed",4294967295)
    try await settled()
    guard let signal=studio.result["observed"] as? [Double], !signal.isEmpty else{throw GSFailure("No signal")}
    try studio.archive(title:"QA · 高精度",comment:"실험 · 実験",export:false)
    studio.reloadLibrary()
    try require(studio.records.count==1 && studio.records[0].settings["seed"]==4294967295,"Seed changed during save")
    studio.set("seed",8)
    try await settled()
    try require(studio.result["observed"] as? [Double] != signal,"Resampling did not change data")
    studio.load(studio.records[0])
    try await settled()
    try require(studio.result["observed"] as? [Double] == signal,"Replay differs from saved signal")
    print("PASS U32 seed / save / reopen / exact replay")
    studio.toggleReference()
    for (i,id) in (swIDs+["ts"]).enumerated(){
        studio.chooseLanguage(AppLanguage.allCases[i%4])
        studio.navigate(id)
        try await settled()
        try require(studio.refResult != nil && studio.instrument==id && studio.params["seed"]==4294967295,"Lost state at "+id)
        try await Task.sleep(nanoseconds:110_000_000)
    }
    studio.transfer()
    for route in ["joint","tomo","archive","scan","device","scan","joint","ts"]{
        studio.navigate(route)
        try await Task.sleep(nanoseconds:350_000_000)
        try require(studio.page==route && studio.message==nil,"Bad route "+route)
    }
    studio.chooseLanguage(.zh)
    for x in [2.0,2.2,2.5,3.0] {studio.set("te0",x)}
    try await settled()
    let check=try studio.lab.call("signal",studio.args)
    try require(studio.result["observed"] as? [Double]==check["observed"] as? [Double],"Stale result")
    try require(studio.refResult?["observed"] as? [Double]==signal,"Lost baseline")
    print("PASS 4 languages / 11 views / TS link / pinned baseline / rapid input")
}
#endif
