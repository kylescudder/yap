import XCTest
@testable import Yap

private struct StubError: Error {}

private final class StubTranscriber: Transcriber {
    var result: Result<String, Error>
    private(set) var received: (samples: Int, sampleRate: Double)?

    init(_ result: Result<String, Error>) { self.result = result }

    func transcribe(_ audio: [Float], sampleRate: Double) async throws -> Transcript {
        received = (audio.count, sampleRate)
        return Transcript(text: try result.get())
    }
}

private final class StubCleaner: Cleaner {
    var result: Result<String, Error>
    private(set) var received: (text: String, category: AppCategory, intensity: CleanupIntensity)?

    init(_ result: Result<String, Error>) { self.result = result }

    func clean(_ transcript: Transcript, context: FieldContext, intensity: CleanupIntensity) async throws -> String {
        received = (transcript.text, context.category, intensity)
        return try result.get()
    }
}

final class DictationPipelineTests: XCTestCase {
    private let codeContext = FieldContext(appName: "Xcode", category: .code)

    func testTranscriptAndContextReachTheCleanerAndItsOutputIsReturned() async throws {
        let transcriber = StubTranscriber(.success("um fix the bug"))
        let cleaner = StubCleaner(.success("Fix the bug."))

        let cleaned = try await DictationPipeline.transcribeAndClean(
            [0.1, 0.2, 0.3], sampleRate: 16_000, transcriber: transcriber, cleaner: cleaner,
            context: codeContext, intensity: .high)

        XCTAssertEqual(cleaned, "Fix the bug.")
        XCTAssertEqual(transcriber.received?.samples, 3)
        XCTAssertEqual(transcriber.received?.sampleRate, 16_000)
        XCTAssertEqual(cleaner.received?.text, "um fix the bug")
        XCTAssertEqual(cleaner.received?.category, .code)
        XCTAssertEqual(cleaner.received?.intensity, .high)
    }

    func testATranscriptionFailureStopsBeforeCleanup() async {
        let cleaner = StubCleaner(.success("unused"))
        do {
            _ = try await DictationPipeline.transcribeAndClean(
                [], sampleRate: 16_000, transcriber: StubTranscriber(.failure(StubError())), cleaner: cleaner,
                context: .empty, intensity: .medium)
            XCTFail("a transcription failure must propagate")
        } catch {
            XCTAssertTrue(error is StubError)
        }
        XCTAssertNil(cleaner.received)
    }

    /// Current macOS behaviour: a cleanup failure fails the dictation (Linux falls back to the raw
    /// transcript). Changing that is a product decision; this test records it.
    func testACleanupFailureFailsTheDictation() async {
        do {
            _ = try await DictationPipeline.transcribeAndClean(
                [], sampleRate: 16_000, transcriber: StubTranscriber(.success("hello")),
                cleaner: StubCleaner(.failure(StubError())), context: .empty, intensity: .medium)
            XCTFail("a cleanup failure must propagate")
        } catch {
            XCTAssertTrue(error is StubError)
        }
    }

    func testFinalizeAppliesPreambleCourtesyAndSnippetsInOrder() {
        let snippets = SnippetStore(fileURL: temporaryFile())
        snippets.add(trigger: "my address", expansion: "42 Yap Street")

        let final = DictationPipeline.finalize(
            "Here is the rewritten text: please send it to MY ADDRESS, thank you.",
            trimCourtesy: true, expandSnippets: snippets.apply(to:))

        XCTAssertEqual(final, "Send it to 42 Yap Street.")
    }

    func testFinalizeKeepsCourtesyWhenTrimmingIsOff() {
        XCTAssertEqual(
            DictationPipeline.finalize("Please send it, thank you.", trimCourtesy: false, expandSnippets: { $0 }),
            "Please send it, thank you.")
    }

    func testNothingIsInsertedForAnEmptyResult() {
        XCTAssertNil(DictationPipeline.finalize("  \n ", trimCourtesy: true, expandSnippets: { $0 }))
        XCTAssertNil(DictationPipeline.finalize("Thank you.", trimCourtesy: true, expandSnippets: { $0 }))
        XCTAssertNil(DictationPipeline.finalizeCommand("Here is the rewritten text:   "))
    }

    func testCommandResultsLoseOnlyTheModelPreamble() {
        XCTAssertEqual(DictationPipeline.finalizeCommand("Here is the corrected text: The quick draft."), "The quick draft.")
        XCTAssertEqual(DictationPipeline.finalizeCommand("Here is the plan: buy milk."), "Here is the plan: buy milk.")
    }
}

func temporaryFile(_ name: String = "store.json") -> URL {
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("YapTests-\(UUID().uuidString)", isDirectory: true)
    try! FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    return directory.appendingPathComponent(name)
}
