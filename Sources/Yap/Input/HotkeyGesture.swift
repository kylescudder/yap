import Foundation

/// Dictation key gestures, independent of the event tap: hold to talk, a lone quick tap cancels,
/// and a double tap locks hands-free until the next press. The clock and cancel timer are injected
/// so the timing rules can be tested without real key events or waiting.
final class HotkeyGesture {
    /// Schedules `action` after `delay` and returns a function that cancels it.
    typealias Scheduler = (_ delay: TimeInterval, _ action: @escaping () -> Void) -> () -> Void

    var onStart: (() -> Void)?   // begin a recording session
    var onStop: (() -> Void)?    // finalize + transcribe
    var onCancel: (() -> Void)?  // discard (lone quick tap)
    var onLock: (() -> Void)?    // entered hands-free (double-tap)

    let holdThreshold: TimeInterval = 0.35
    let doubleTapWindow: TimeInterval = 0.5

    private let now: () -> Date
    private let schedule: Scheduler

    private var isDown = false
    private var sessionActive = false
    private var locked = false
    private var ignoreNextUp = false
    private var pressDownTime: Date?
    private var lastDownTime: Date?
    private var cancelPending: (() -> Void)?

    init(now: @escaping () -> Date = Date.init, schedule: @escaping Scheduler = HotkeyGesture.mainRunLoopTimer) {
        self.now = now
        self.schedule = schedule
    }

    static func mainRunLoopTimer(delay: TimeInterval, action: @escaping () -> Void) -> () -> Void {
        let timer = Timer(timeInterval: delay, repeats: false) { _ in action() }
        RunLoop.main.add(timer, forMode: .common)
        return { timer.invalidate() }
    }

    func reset() {
        isDown = false
        sessionActive = false
        locked = false
        ignoreNextUp = false
        pressDownTime = nil
        lastDownTime = nil
        cancelPending?()
        cancelPending = nil
    }

    func setPressed(_ pressed: Bool, isRepeat: Bool) {
        if isRepeat { return }
        if pressed {
            guard !isDown else { return }
            isDown = true
            keyDown()
        } else {
            guard isDown else { return }
            isDown = false
            keyUp()
        }
    }

    private func keyDown() {
        let now = now()
        let isDoubleTap = lastDownTime.map { now.timeIntervalSince($0) <= doubleTapWindow } ?? false
        lastDownTime = now
        cancelPending?(); cancelPending = nil

        if locked {
            locked = false
            sessionActive = false
            ignoreNextUp = true
            onStop?()
            return
        }
        if isDoubleTap {
            if !sessionActive { sessionActive = true; onStart?() }
            locked = true
            onLock?()
            return
        }
        if !sessionActive { sessionActive = true; onStart?() }
        pressDownTime = now
    }

    private func keyUp() {
        if ignoreNextUp { ignoreNextUp = false; return }
        guard sessionActive, !locked else { return }

        let now = now()
        let duration = now.timeIntervalSince(pressDownTime ?? now)
        if duration >= holdThreshold {
            sessionActive = false
            onStop?()
        } else {
            schedulePendingCancel()
        }
    }

    private func schedulePendingCancel() {
        cancelPending?()
        cancelPending = schedule(doubleTapWindow) { [weak self] in
            guard let self else { return }
            self.sessionActive = false
            self.cancelPending = nil
            self.onCancel?()
        }
    }
}
