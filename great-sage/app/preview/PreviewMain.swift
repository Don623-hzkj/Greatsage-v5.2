// 离线渲染 ContentView 为 PNG（用于设计评审/操作手册配图）
import AppKit
import SwiftUI

@main
struct PreviewRenderer {
    static func main() {
        MainActor.assumeIsolated {
            let out = CommandLine.arguments.count > 1
                ? CommandLine.arguments[1] : "/tmp/greatsage_preview.png"
            let state = AppState()
            state.phase = .done
            state.statusText = "完成 · 用时 128.0 s"
            state.elapsed = 128.0
            state.metrics = [
                Metric(label: "C_TS", value: "0.893", note: "± 0.015（真值 0.91）"),
                Metric(label: "PHANTOM 95% 覆盖率", value: "93.6 %",
                       note: "20 例噪声实现 · 11 检验项"),
                Metric(label: "数据组合", value: "6", note: "DI / TS / He-BES 的不同组合"),
            ]
            state.summaryTitle = Scenario.profileJoint.title
            state.summarySubtitle = Scenario.profileJoint.subtitle
            state.outputDir = FileManager.default.currentDirectoryPath + "/outputs/profile_joint"
            let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
            let fig = root.appendingPathComponent("outputs/profile_joint/profiles.png")
            state.figure = NSImage(contentsOf: fig)
            state.logLines = [
                "[greatsage-app] $ .venv/bin/python examples/profile_joint/run.py --quick",
                "  [            全部] 8 组观测  block_acc=0.66 joint_acc=0.30   32.8s  ESS(ne)=10896",
                "  [    DI+TS+virt] 7 组观测  block_acc=0.88 joint_acc=0.26   14.9s  ESS(ne)=15609",
                "  phantom: 20 个噪声实现，整体 95% 覆盖率 = 0.936",
                "[greatsage-app] ok in 128.0s",
            ]
            let view = ContentView(state: state)
                .frame(width: 940, height: 720)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            guard let image = renderer.nsImage,
                  let tiff = image.tiffRepresentation,
                  let rep = NSBitmapImageRep(data: tiff),
                  let png = rep.representation(using: .png, properties: [:]) else {
                print("render failed")
                return
            }
            try? png.write(to: URL(fileURLWithPath: out))
            print("preview -> \(out)")
        }
    }
}
