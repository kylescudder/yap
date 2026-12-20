import Foundation

/// The engine-independent core of a dictation: speech → cleaned text → the text to insert.
/// `DictationController` owns recording, the overlay, insertion and history around it.
enum DictationPipeline {
    /// Stage 1 + Stage 2. Errors from either stage propagate; there is no raw-transcript fallback.
    static func transcribeAndClean(
        _ audio: [Float], sampleRate: Double, transcriber: Transcriber, cleaner: Cleaner,
        context: FieldContext, intensity: CleanupIntensity
    ) async throws -> String {
        let transcript = try await transcriber.transcribe(audio, sampleRate: sampleRate)
        return try await cleaner.clean(transcript, context: context, intensity: intensity)
    }

    /// Deterministic output policy for dictation: strip a model preamble, optionally trim
    /// courtesy phrases, then expand snippets. Returns nil when nothing should be inserted.
    static func finalize(_ cleaned: String, trimCourtesy: Bool, expandSnippets: (String) -> String) -> String? {
        var polished = OutputPolisher.stripPreamble(cleaned)
        if trimCourtesy { polished = OutputPolisher.trimCourtesy(polished) }
        let trimmed = polished.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        return expandSnippets(trimmed)
    }

    /// Output policy for Command Mode results. Returns nil when nothing should be inserted.
    static func finalizeCommand(_ result: String) -> String? {
        let out = OutputPolisher.stripPreamble(result).trimmingCharacters(in: .whitespacesAndNewlines)
        return out.isEmpty ? nil : out
    }
}
