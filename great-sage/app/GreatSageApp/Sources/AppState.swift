import AppKit
import Foundation
import SwiftUI

enum Scenario: String, CaseIterable, Identifiable {
    case profileJoint = "profile_joint"
    case magnetics = "mastu_magnetics"
    case mastReal = "mast_real"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .profileJoint: return "联合剖面"
        case .magnetics: return "平衡库"
        case .mastReal: return "真实炮数据"
        }
    }

    var title: String {
        switch self {
        case .profileJoint: return "示例 1 · 托卡马克联合剖面推断"
        case .magnetics: return "示例 2 · MAST-U 磁诊断 + 干涉仪"
        case .mastReal: return "示例 3 · 真实 MAST 炮数据"
        }
    }

    var subtitle: String {
        switch self {
        case .profileJoint: return "DI + TS + He-BES + 虚拟观测 · 合成 phantom · GP 剖面 + 精确 C_TS"
        case .magnetics: return "FreeGSNKE 平衡响应库 · 自适应 Metropolis · 合成数据"
        case .mastReal: return "FAIR-MAST Level-2 v3 · 真实 TS + 干涉仪 + EFIT 几何"
        }
    }

    var fullOutputDir: String {
        switch self {
        case .profileJoint: return "outputs/profile_joint"
        case .magnetics: return "outputs/mastu_magnetics"
        case .mastReal: return "outputs/mast_real"
        }
    }

    var quickOutputDir: String { "outputs/app/\(rawValue)" }
}

enum RunMode: String, CaseIterable, Identifiable {
    case quick, full
    var id: String { rawValue }
    var label: String { self == .quick ? "快速" : "完整" }
    var hint: String {
        self == .quick ? "约 5–40 秒，小样本冒烟"
                       : "2–3 分钟，完整样本与 phantom"
    }
}

enum Phase {
    case idle, running, done, failed
}

/// 行缓冲（跨 Pipe 回调安全）
final class LineBuffer: @unchecked Sendable {
    var text = ""
}

struct Metric: Identifiable {
    let id = UUID()
    let label: String
    let value: String
    let note: String
}

struct Summary: Codable {
    let scenario: String
    let title: String
    let subtitle: String
    let status: String
    let metrics: [[String]]
    let figure: String?
    let out_dir: String
    let elapsed_s: Double?
    let finished_at: String

    var metricItems: [Metric] {
        metrics.compactMap { row in
            guard row.count >= 3 else { return nil }
            return Metric(label: row[0], value: row[1], note: row[2])
        }
    }
}

@MainActor
final class AppState: ObservableObject {
    @Published var scenario: Scenario = .profileJoint {
        didSet { UserDefaults.standard.set(scenario.rawValue, forKey: "scenario")
                 scheduleLoadExisting() }
    }
    @Published var mode: RunMode = .quick {
        didSet { UserDefaults.standard.set(mode.rawValue, forKey: "mode") }
    }
    @Published var phase: Phase = .idle
    @Published var statusText: String = "就绪"
    @Published var logLines: [String] = []
    @Published var metrics: [Metric] = []
    @Published var summaryTitle: String = ""
    @Published var summarySubtitle: String = ""
    @Published var figure: NSImage?
    @Published var elapsed: Double = 0
    @Published var outputDir: String = ""

    private var process: Process?
    private var timer: Timer?
    private var loadWorkItem: DispatchWorkItem?

    init() {
        if let raw = UserDefaults.standard.string(forKey: "scenario"),
           let s = Scenario(rawValue: raw) { scenario = s }
        if let raw = UserDefaults.standard.string(forKey: "mode"),
           let m = RunMode(rawValue: raw) { mode = m }
        summaryTitle = scenario.title
        summarySubtitle = scenario.subtitle
        loadExisting()
    }

    // MARK: paths

    func resolveRoot() -> URL? {
        if let env = ProcessInfo.processInfo.environment["GREAT_SAGE_ROOT"],
           FileManager.default.fileExists(atPath: env + "/examples") {
            return URL(fileURLWithPath: env)
        }
        let bundleParent = Bundle.main.bundleURL.deletingLastPathComponent()
        if FileManager.default.fileExists(atPath: bundleParent.appendingPathComponent("examples").path) {
            return bundleParent
        }
        return nil
    }

    var pythonURL: URL? {
        guard let root = resolveRoot() else { return nil }
        let url = root.appendingPathComponent(".venv/bin/python")
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    func outputURL(for mode: RunMode) -> URL? {
        guard let root = resolveRoot() else { return nil }
        let rel = mode == .quick ? scenario.quickOutputDir : scenario.fullOutputDir
        return root.appendingPathComponent(rel)
    }

    // MARK: existing results

    func scheduleLoadExisting() {
        loadWorkItem?.cancel()
        let work = DispatchWorkItem { [weak self] in
            Task { @MainActor in self?.loadExisting() }
        }
        loadWorkItem = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15, execute: work)
    }

    func loadExisting() {
        guard phase != .running else { return }
        guard let python = pythonURL, let root = resolveRoot() else {
            setError("找不到项目目录或 .venv/bin/python。请把 GreatSage.app 放在 great-sage/ 目录下运行。")
            return
        }
        let out = root.appendingPathComponent(scenario.fullOutputDir)
        let args = ["-m", "greatsage.app_backend", "--summary-only",
                    "--scenario", scenario.rawValue, "--out", out.path]
        runSync(python: python, args: args, cwd: root) { [weak self] output in
            Task { @MainActor in
                guard let self else { return }
                guard let summary = Self.parseSummary(from: output) else {
                    self.phase = .idle
                    self.statusText = "尚无结果 · 点「运行」开始"
                    self.metrics = []
                    self.figure = nil
                    self.outputDir = out.path
                    if self.summaryTitle.isEmpty { self.summaryTitle = self.scenario.title }
                    return
                }
                self.apply(summary)
                self.phase = .done
                self.statusText = "已载入现有结果 · \(summary.finished_at)"
            }
        }
    }

    // MARK: run / cancel

    func run() {
        guard phase != .running else { return }
        guard let python = pythonURL, let root = resolveRoot() else {
            setError("找不到项目目录或 .venv/bin/python（应用需位于 great-sage/ 目录）。")
            return
        }
        guard let out = outputURL(for: mode) else { return }
        try? FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)

        logLines = []
        metrics = []
        figure = nil
        phase = .running
        elapsed = 0
        statusText = "运行中 · \(scenario.label) / \(mode.label)"
        outputDir = out.path
        let started = Date()
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.phase == .running else { return }
                self.elapsed = Date().timeIntervalSince(started)
            }
        }

        let args = ["-m", "greatsage.app_backend",
                    "--scenario", scenario.rawValue,
                    "--mode", mode.rawValue,
                    "--out", out.path]

        let proc = Process()
        proc.executableURL = python
        proc.arguments = args
        proc.currentDirectoryURL = root
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc.environment = env
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = pipe
        let lineBuffer = LineBuffer()
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty, let chunk = String(data: data, encoding: .utf8) else { return }
            lineBuffer.text += chunk
            var lines: [String] = []
            while let idx = lineBuffer.text.firstIndex(of: "\n") {
                lines.append(String(lineBuffer.text[lineBuffer.text.startIndex..<idx]))
                lineBuffer.text = String(lineBuffer.text[lineBuffer.text.index(after: idx)...])
            }
            guard !lines.isEmpty else { return }
            Task { @MainActor in
                self?.appendLog(lines)
            }
        }
        proc.terminationHandler = { [weak self] finished in
            pipe.fileHandleForReading.readabilityHandler = nil
            Task { @MainActor in
                self?.finish(exitCode: finished.terminationStatus, started: started, out: out)
            }
        }
        do {
            try proc.run()
            process = proc
        } catch {
            setError("无法启动 Python 后端：\(error.localizedDescription)")
        }
    }

    func cancel() {
        timer?.invalidate()
        process?.terminate()
        phase = .failed
        statusText = "已取消"
    }

    // MARK: finishing

    private func finish(exitCode: Int32, started: Date, out: URL) {
        timer?.invalidate()
        elapsed = Date().timeIntervalSince(started)
        process = nil
        let summaryURL = out.appendingPathComponent("app_summary.json")
        if exitCode == 0,
           let data = try? Data(contentsOf: summaryURL),
           let summary = try? JSONDecoder().decode(Summary.self, from: data) {
            apply(summary)
            phase = .done
            statusText = String(format: "完成 · 用时 %.1f s", elapsed)
        } else {
            phase = .failed
            statusText = "运行失败（退出码 \(exitCode)）· 查看日志"
            appendLog(["[greatsage-app] 运行失败，退出码 \(exitCode)"])
        }
    }

    private func apply(_ summary: Summary) {
        summaryTitle = summary.title
        summarySubtitle = summary.subtitle
        metrics = summary.metricItems
        func resolve(_ path: String) -> String {
            if path.hasPrefix("/") { return path }
            return resolveRoot()?.appendingPathComponent(path).path ?? path
        }
        outputDir = resolve(summary.out_dir)
        if let path = summary.figure.map(resolve), FileManager.default.fileExists(atPath: path) {
            figure = NSImage(contentsOfFile: path)
        } else {
            figure = nil
        }
    }

    private func appendLog(_ lines: [String]) {
        for line in lines where !line.isEmpty {
            logLines.append(line)
        }
        if logLines.count > 300 {
            logLines.removeFirst(logLines.count - 300)
        }
    }

    private func setError(_ message: String) {
        phase = .failed
        statusText = message
        appendLog(["[greatsage-app] " + message])
    }

    // MARK: helpers

    private func runSync(python: URL, args: [String], cwd: URL,
                         completion: @escaping (String) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let proc = Process()
            proc.executableURL = python
            proc.arguments = args
            proc.currentDirectoryURL = cwd
            let pipe = Pipe()
            proc.standardOutput = pipe
            proc.standardError = Pipe()
            do {
                try proc.run()
            } catch {
                completion("")
                return
            }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            proc.waitUntilExit()
            completion(String(data: data, encoding: .utf8) ?? "")
        }
    }

    nonisolated static func parseSummary(from output: String) -> Summary? {
        for line in output.split(separator: "\n").reversed() {
            let text = String(line).trimmingCharacters(in: .whitespaces)
            guard text.hasPrefix("{"), let data = text.data(using: .utf8) else { continue }
            if let summary = try? JSONDecoder().decode(Summary.self, from: data) {
                return summary
            }
        }
        return nil
    }

    func openOutputFolder() {
        guard !outputDir.isEmpty else { return }
        NSWorkspace.shared.open(URL(fileURLWithPath: outputDir))
    }

    func openManual() {
        guard let root = resolveRoot() else { return }
        let manual = root.appendingPathComponent("操作手册.md")
        if FileManager.default.fileExists(atPath: manual.path) {
            NSWorkspace.shared.open(manual)
        }
    }

    func openResultsJSON() {
        guard !outputDir.isEmpty else { return }
        let json = URL(fileURLWithPath: outputDir).appendingPathComponent("results.json")
        if FileManager.default.fileExists(atPath: json.path) {
            NSWorkspace.shared.open(json)
        }
    }
}
