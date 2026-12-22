import SwiftUI

struct ContentView: View {
    @ObservedObject var state: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
                .padding(.horizontal, DS.pagePadding)
                .padding(.top, 16)
                .padding(.bottom, 10)

            controls
                .padding(.horizontal, DS.pagePadding)
                .padding(.bottom, 10)

            Divider().overlay(DS.hairline.opacity(0.6))

            VStack(alignment: .leading, spacing: 12) {
                statusRow
                if state.metrics.isEmpty && state.phase != .running {
                    emptyState
                } else {
                    metricsRow
                    if let figure = state.figure {
                        figureCard(figure)
                    }
                }
                Spacer(minLength: 0)
                logCard
            }
            .padding(.horizontal, DS.pagePadding)
            .padding(.vertical, 12)
            .frame(maxHeight: .infinity, alignment: .top)

            Divider().overlay(DS.hairline.opacity(0.6))
            footer
                .padding(.horizontal, DS.pagePadding)
                .padding(.vertical, 10)
        }
        .frame(minWidth: 820, minHeight: 720)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    // MARK: header

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text("Great Sage")
                    .font(DS.title())
                    .foregroundStyle(DS.ink)
                Text("聚变诊断贝叶斯推断")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(DS.secondary)
                Spacer()
                Text(state.scenario.fullOutputDir)
                    .font(DS.monoSmall())
                    .foregroundStyle(DS.secondary.opacity(0.7))
            }
            Text(state.summarySubtitle)
                .font(DS.caption())
                .foregroundStyle(DS.secondary)
                .lineLimit(1)
        }
    }

    // MARK: controls

    private var controls: some View {
        HStack(spacing: 12) {
            SegmentedButtons(options: Scenario.allCases,
                             label: { $0.label },
                             selection: $state.scenario,
                             disabled: state.phase == .running)
                .frame(width: 250)

            SegmentedButtons(options: RunMode.allCases,
                             label: { $0.label },
                             selection: $state.mode,
                             disabled: state.phase == .running)
                .frame(width: 130)

            Text(state.mode.hint)
                .font(DS.caption())
                .foregroundStyle(DS.secondary)

            Spacer()

            if state.phase == .running {
                Button {
                    state.cancel()
                } label: {
                    Label("取消", systemImage: "stop.fill")
                }
                .buttonStyle(SecondaryButtonStyle())
                .keyboardShortcut(".", modifiers: .command)
            }

            Button {
                state.run()
            } label: {
                Label("运行", systemImage: "play.fill")
            }
            .buttonStyle(PrimaryButtonStyle())
            .keyboardShortcut("r", modifiers: .command)
            .disabled(state.phase == .running || state.pythonURL == nil)
        }
    }

    // MARK: status

    private var statusRow: some View {
        HStack(spacing: DS.gap) {
            Circle()
                .fill(statusColor)
                .frame(width: 8, height: 8)
            Text(state.statusText)
                .font(DS.body())
                .foregroundStyle(state.phase == .failed ? DS.amber : DS.ink)
            if state.phase == .running {
                ProgressView()
                    .controlSize(.small)
                    .padding(.leading, 2)
                Text(String(format: "%.1f s", state.elapsed))
                    .font(DS.monoSmall())
                    .foregroundStyle(DS.secondary)
            }
            Spacer()
        }
        .frame(height: 20)
    }

    private var statusColor: Color {
        switch state.phase {
        case .idle: return DS.secondary.opacity(0.5)
        case .running: return DS.accent
        case .done: return DS.accent
        case .failed: return DS.amber
        }
    }

    // MARK: metrics

    private var metricsRow: some View {
        HStack(spacing: DS.blockGap) {
            ForEach(state.metrics) { metric in
                Card {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(metric.label)
                            .font(DS.caption())
                            .foregroundStyle(DS.secondary)
                            .textCase(.uppercase)
                            .tracking(0.6)
                        Text(metric.value)
                            .font(DS.number())
                            .foregroundStyle(DS.accent)
                            .lineLimit(1)
                            .minimumScaleFactor(0.75)
                        Text(metric.note)
                            .font(DS.caption())
                            .foregroundStyle(DS.secondary)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity)
    }

    private func figureCard(_ image: NSImage) -> some View {
        Card(padding: 12) {
            VStack(alignment: .leading, spacing: DS.gap) {
                Text("结果图")
                    .font(DS.caption())
                    .foregroundStyle(DS.secondary)
                    .textCase(.uppercase)
                    .tracking(0.6)
                GeometryReader { geo in
                    Image(nsImage: image)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .frame(width: geo.size.width, height: 210)
                }
                .frame(height: 210)
                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
        }
    }

    private var emptyState: some View {
        Card {
            HStack(spacing: 14) {
                Image(systemName: "waveform.path.ecg")
                    .font(.system(size: 26, weight: .light))
                    .foregroundStyle(DS.accent)
                VStack(alignment: .leading, spacing: 4) {
                    Text("还没有结果")
                        .font(DS.section())
                    Text("选择场景后点「运行」（⌘R）；或把已有的 outputs 结果载入。")
                        .font(DS.caption())
                        .foregroundStyle(DS.secondary)
                }
                Spacer()
            }
            .padding(.vertical, 6)
        }
    }

    // MARK: log

    private var logCard: some View {
        Card(padding: 12) {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("日志")
                        .font(DS.caption())
                        .foregroundStyle(DS.secondary)
                        .textCase(.uppercase)
                        .tracking(0.6)
                    Spacer()
                    Text("\(state.logLines.count) 行")
                        .font(DS.monoSmall())
                        .foregroundStyle(DS.secondary.opacity(0.7))
                }
                VStack(alignment: .leading, spacing: 2) {
                    if state.logLines.isEmpty {
                        Text(state.phase == .running ? "等待输出…"
                             : "（仅载入已有结果，无本次运行日志；点「运行」查看实时日志）")
                            .font(DS.monoSmall())
                            .foregroundStyle(DS.secondary.opacity(0.7))
                    }
                    ForEach(Array(state.logLines.suffix(5).enumerated()),
                            id: \.offset) { _, line in
                        Text(line)
                            .font(DS.monoSmall())
                            .foregroundStyle(DS.secondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Spacer(minLength: 0)
                }
                .frame(height: 60, alignment: .topLeading)
                .clipped()
            }
        }
    }

    // MARK: footer

    private var footer: some View {
        HStack(spacing: DS.gap) {
            Button("在 Finder 中显示") { state.openOutputFolder() }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(state.outputDir.isEmpty)
            Button("打开 results.json") { state.openResultsJSON() }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(state.outputDir.isEmpty)
            Spacer()
            Button("操作手册") { state.openManual() }
                .buttonStyle(SecondaryButtonStyle())
            Text("⌘R 运行 · ⌘. 取消")
                .font(DS.monoSmall())
                .foregroundStyle(DS.secondary.opacity(0.7))
        }
    }
}
