import SwiftUI

@main
struct GreatSageApp: App {
    @StateObject private var state = AppState()

    var body: some Scene {
        WindowGroup("Great Sage") {
            ContentView(state: state)
        }
        .windowResizability(.contentMinSize)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("分析") {
                Button("运行") { state.run() }
                    .keyboardShortcut("r", modifiers: .command)
                    .disabled(state.phase == .running)
                Button("取消") { state.cancel() }
                    .keyboardShortcut(".", modifiers: .command)
                    .disabled(state.phase != .running)
                Divider()
                Button("重新载入现有结果") { state.loadExisting() }
                    .keyboardShortcut("l", modifiers: .command)
            }
            CommandMenu("帮助") {
                Button("操作手册") { state.openManual() }
                    .keyboardShortcut("?", modifiers: .command)
                Button("在 Finder 中显示输出") { state.openOutputFolder() }
                    .keyboardShortcut("o", modifiers: .command)
            }
        }
    }
}
