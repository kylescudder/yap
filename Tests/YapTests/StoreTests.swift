import XCTest
@testable import Yap

final class SnippetStoreTests: XCTestCase {
    func testSnippetsPersistAcrossReopenAndRemovalIsSaved() {
        let file = temporaryFile("snippets.json")
        let store = SnippetStore(fileURL: file)
        store.add(trigger: "  sign off ", expansion: " Cheers ")
        store.add(trigger: "my address", expansion: "1 Example Street")

        let reopened = SnippetStore(fileURL: file)
        XCTAssertEqual(reopened.snippets.map(\.trigger), ["sign off", "my address"])
        XCTAssertEqual(reopened.snippets.first?.expansion, "Cheers")

        reopened.remove(reopened.snippets[0].id)
        XCTAssertEqual(SnippetStore(fileURL: file).snippets.map(\.trigger), ["my address"])
    }

    func testEmptyTriggersOrExpansionsAreRejected() {
        let store = SnippetStore(fileURL: temporaryFile())
        store.add(trigger: "   ", expansion: "text")
        store.add(trigger: "trigger", expansion: "\n")
        XCTAssertTrue(store.snippets.isEmpty)
    }

    func testExpansionMatchesWholePhrasesCaseInsensitively() {
        let store = SnippetStore(fileURL: temporaryFile())
        store.add(trigger: "address", expansion: "location")
        store.add(trigger: "résumé", expansion: "curriculum vitae")

        XCTAssertEqual(store.apply(to: "Send my RÉSUMÉ and ADDRESS."), "Send my curriculum vitae and location.")
        XCTAssertEqual(store.apply(to: "Keep my_address and addresses."), "Keep my_address and addresses.")
    }

    func testTriggersAndExpansionsAreLiteralNotPatterns() {
        let store = SnippetStore(fileURL: temporaryFile())
        store.add(trigger: "a.b", expansion: "$1 cost")
        XCTAssertEqual(store.apply(to: "axb versus a.b"), "axb versus $1 cost")
    }

    func testUnreadableFileStartsEmptyAndIsNotOverwrittenUntilAChange() throws {
        let file = temporaryFile()
        try Data("not json".utf8).write(to: file)
        XCTAssertTrue(SnippetStore(fileURL: file).snippets.isEmpty)
        XCTAssertEqual(try String(contentsOf: file, encoding: .utf8), "not json")
    }
}

final class HistoryStoreTests: XCTestCase {
    func testEntriesAreNewestFirstAndPersistAcrossReopen() {
        let file = temporaryFile("history.json")
        let store = HistoryStore(fileURL: file)
        store.add(text: "First.", appName: "Notes")
        store.add(text: "  Second.  ", appName: nil)

        let reopened = HistoryStore(fileURL: file)
        XCTAssertEqual(reopened.entries.map(\.text), ["Second.", "First."])
        XCTAssertEqual(reopened.entries.last?.appName, "Notes")
    }

    func testBlankTextIsNotRecorded() {
        let store = HistoryStore(fileURL: temporaryFile())
        store.add(text: " \n ", appName: "Notes")
        XCTAssertTrue(store.entries.isEmpty)
    }

    func testHistoryIsCappedAtTwoHundredNewestEntries() {
        let file = temporaryFile()
        let store = HistoryStore(fileURL: file)
        for index in 0...200 { store.add(text: "entry \(index)", appName: nil) }

        let reopened = HistoryStore(fileURL: file)
        XCTAssertEqual(reopened.entries.count, 200)
        XCTAssertEqual(reopened.entries.first?.text, "entry 200")
        XCTAssertEqual(reopened.entries.last?.text, "entry 1")
    }

    func testClearIsPersisted() {
        let file = temporaryFile()
        let store = HistoryStore(fileURL: file)
        store.add(text: "Private.", appName: nil)
        store.clear()
        XCTAssertTrue(HistoryStore(fileURL: file).entries.isEmpty)
    }
}

final class AppSettingsTests: XCTestCase {
    private var suiteName: String!
    private var defaults: UserDefaults!

    override func setUp() {
        super.setUp()
        suiteName = "YapTests-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suiteName)
        super.tearDown()
    }

    func testDefaultsMatchTheDocumentedFirstRunBehaviour() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertEqual(settings.cleanupIntensity, .medium)
        XCTAssertEqual(settings.audioMode, .pause)
        XCTAssertEqual(settings.duckLevel, 0.15)
        XCTAssertTrue(settings.trimCourtesy)
        XCTAssertEqual(settings.pushToTalkKey, .pushToTalkDefault)
        XCTAssertEqual(settings.commandKey, .commandDefault)
    }

    func testChangesPersistToANewInstance() {
        let settings = AppSettings(defaults: defaults)
        let f5 = KeyBinding(keyCode: 96, modifiers: 0, isModifierOnly: false, display: "F5")
        settings.cleanupIntensity = .max
        settings.audioMode = .lower
        settings.duckLevel = 0.4
        settings.trimCourtesy = false
        settings.pushToTalkKey = f5

        let reloaded = AppSettings(defaults: defaults)
        XCTAssertEqual(reloaded.cleanupIntensity, .max)
        XCTAssertEqual(reloaded.audioMode, .lower)
        XCTAssertEqual(reloaded.duckLevel, 0.4)
        XCTAssertFalse(reloaded.trimCourtesy)
        XCTAssertEqual(reloaded.pushToTalkKey, f5)
        XCTAssertTrue(reloaded.pushToTalkKey.interceptsTyping)
        XCTAssertEqual(reloaded.commandKey, .commandDefault)
    }

    func testUnknownStoredValuesFallBackToDefaults() {
        defaults.set("extreme", forKey: "cleanupIntensity")
        defaults.set("mute", forKey: "dictationAudioMode")
        defaults.set(Data("garbage".utf8), forKey: "pushToTalkKeyBinding")

        let settings = AppSettings(defaults: defaults)
        XCTAssertEqual(settings.cleanupIntensity, .medium)
        XCTAssertEqual(settings.audioMode, .pause)
        XCTAssertEqual(settings.pushToTalkKey, .pushToTalkDefault)
    }
}

final class PerAppRulesTests: XCTestCase {
    func testFocusedAppsMapToTheirWritingCategory() {
        XCTAssertEqual(PerAppRules.category(bundleID: "com.apple.mail", name: "Mail"), .email)
        XCTAssertEqual(PerAppRules.category(bundleID: "com.tinyspeck.slackmacgap", name: "Slack"), .chat)
        XCTAssertEqual(PerAppRules.category(bundleID: "com.todesktop.230313mzl4w4u92", name: "Cursor"), .code)
        XCTAssertEqual(PerAppRules.category(bundleID: "md.obsidian", name: "Obsidian"), .notes)
        XCTAssertEqual(PerAppRules.category(bundleID: "com.apple.Safari", name: "Safari"), .other)
        XCTAssertEqual(PerAppRules.category(bundleID: nil, name: "  "), .other)
    }
}
