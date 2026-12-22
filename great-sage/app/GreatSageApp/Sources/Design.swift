import SwiftUI


enum DS {
    static let accent = Color(red: 0.06, green: 0.43, blue: 0.39)      // #0F6E63
    static let accentSoft = Color(red: 0.06, green: 0.43, blue: 0.39).opacity(0.12)
    static let amber = Color(red: 0.71, green: 0.41, blue: 0.05)       // #B4690E
    static let ink = Color(nsColor: .labelColor)
    static let secondary = Color(nsColor: .secondaryLabelColor)
    static let hairline = Color(nsColor: .separatorColor)
    static let cardFill = Color(nsColor: .controlBackgroundColor)

    static let pagePadding: CGFloat = 24
    static let gap: CGFloat = 8
    static let blockGap: CGFloat = 16
    static let radius: CGFloat = 10

    static func title() -> Font { .system(size: 26, weight: .semibold) }
    static func section() -> Font { .system(size: 15, weight: .semibold) }
    static func body() -> Font { .system(size: 13) }
    static func caption() -> Font { .system(size: 11) }
    static func number() -> Font { .system(size: 22, weight: .semibold).monospacedDigit() }
    static func monoSmall() -> Font { .system(size: 11, design: .monospaced) }
}

struct Card<Content: View>: View {
    var padding: CGFloat = DS.blockGap
    @ViewBuilder var content: Content

    var body: some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: DS.radius, style: .continuous)
                    .fill(DS.cardFill)
            )
            .overlay(
                RoundedRectangle(cornerRadius: DS.radius, style: .continuous)
                    .stroke(DS.hairline.opacity(0.7), lineWidth: 1)
            )
    }
}

struct PrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(.white)
            .padding(.horizontal, 16)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(DS.accent.opacity(configuration.isPressed ? 0.8 : 1.0))
            )
    }
}

struct SecondaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12))
            .foregroundStyle(configuration.isPressed ? DS.accent : DS.secondary)
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(configuration.isPressed ? DS.accentSoft : Color.clear)
            )
    }
}


struct SegmentedButtons<T: Hashable>: View {
    let options: [T]
    let label: (T) -> String
    @Binding var selection: T
    var disabled: Bool = false

    var body: some View {
        HStack(spacing: 2) {
            ForEach(Array(options.enumerated()), id: \.offset) { _, option in
                let selected = option == selection
                Button {
                    selection = option
                } label: {
                    Text(label(option))
                        .font(.system(size: 12, weight: selected ? .semibold : .regular))
                        .foregroundStyle(selected ? DS.accent : DS.secondary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .frame(maxWidth: .infinity)
                        .background(
                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                .fill(selected ? DS.accentSoft : Color.clear)
                        )
                }
                .buttonStyle(.plain)
                .disabled(disabled)
            }
        }
        .padding(2)
        .background(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(Color(nsColor: .controlBackgroundColor))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(DS.hairline.opacity(0.7), lineWidth: 1)
        )
        .opacity(disabled ? 0.55 : 1)
    }
}
