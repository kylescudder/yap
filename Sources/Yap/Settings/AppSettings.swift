import Foundation
import Combine

/// What Yap does to other apps' audio while you dictate.
enum DictationAudioMode: String, CaseIterable, Identifiable {
    case off, lower, pause
    var id: String { rawValue }
    var displayName: String {
        switch self {
        case .off:   return "Do nothing"
        case .lower: return "Lower volume"
        case .pause: return "Pause playback"
        }
    }
}

enum CleanupIntensity: String, CaseIterable, Identifiable {
    case off, light, medium, high, max
    var id: String { rawValue }
    var displayName: String {
        switch self {
        case .off:    return "Off"
        case .light:  return "Light"
        case .medium: return "Medium"
        case .high:   return "High"
        case .max:    return "Max"
        }
    }
}

/// UserDefaults-backed preferences. Named `AppSettings` (not `Settings`) to avoid clashing
/// with SwiftUI's `Settings` scene type.
final class AppSettings: ObservableObject {
    static let shared = AppSettings()

    private let defaults: UserDefaults

    @Published var cleanupIntensity: CleanupIntensity {
        didSet { defaults.set(cleanupIntensity.rawValue, forKey: Keys.intensity) }
    }
    @Published var pushToTalkKey: KeyBinding {
        didSet { saveBinding(pushToTalkKey, Keys.pushToTalkKey) }
    }
    @Published var commandKey: KeyBinding {
        didSet { saveBinding(commandKey, Keys.commandKey) }
    }
    /// What to do to other apps' audio while dictating.
    @Published var audioMode: DictationAudioMode {
        didSet { defaults.set(audioMode.rawValue, forKey: Keys.audioMode) }
    }
    /// Target output level while speaking, for `.lower` mode (0 = mute … 1 = unchanged).
    @Published var duckLevel: Double {
        didSet { defaults.set(duckLevel, forKey: Keys.duckLevel) }
    }
    /// Trim "please"/"thank you" at sentence boundaries, keeping them mid-sentence.
    @Published var trimCourtesy: Bool {
        didSet { defaults.set(trimCourtesy, forKey: Keys.trimCourtesy) }
    }

    private enum Keys {
        static let intensity = "cleanupIntensity"
        static let pushToTalkKey = "pushToTalkKeyBinding"
        static let commandKey = "commandKeyBinding"
        static let audioMode = "dictationAudioMode"
        static let duckLevel = "duckLevel"
        static let trimCourtesy = "trimCourtesy"
    }

    private convenience init() {
        self.init(defaults: .standard)
    }

    /// Reads preferences from `defaults`. `shared` uses the standard domain; tests use a suite.
    init(defaults: UserDefaults) {
        self.defaults = defaults
        cleanupIntensity = CleanupIntensity(rawValue: defaults.string(forKey: Keys.intensity) ?? "") ?? .medium
        pushToTalkKey = AppSettings.loadBinding(defaults, Keys.pushToTalkKey) ?? .pushToTalkDefault
        commandKey = AppSettings.loadBinding(defaults, Keys.commandKey) ?? .commandDefault
        audioMode = DictationAudioMode(rawValue: defaults.string(forKey: Keys.audioMode) ?? "") ?? .pause
        duckLevel = defaults.object(forKey: Keys.duckLevel) as? Double ?? 0.15
        trimCourtesy = defaults.object(forKey: Keys.trimCourtesy) as? Bool ?? true
    }

    private func saveBinding(_ binding: KeyBinding, _ key: String) {
        if let data = try? JSONEncoder().encode(binding) { defaults.set(data, forKey: key) }
    }

    private static func loadBinding(_ defaults: UserDefaults, _ key: String) -> KeyBinding? {
        guard let data = defaults.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(KeyBinding.self, from: data)
    }
}
