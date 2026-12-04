import XCTest
@testable import Yap

/// Drives `HotkeyGesture` with a manual clock and timer, so timing rules are exact and instant.
final class HotkeyGestureTests: XCTestCase {
    private var clock = Date(timeIntervalSince1970: 1_000)
    private var timers: [(fireAt: Date, action: () -> Void, cancelled: Bool)] = []
    private var events: [String] = []
    private var gesture: HotkeyGesture!

    override func setUp() {
        super.setUp()
        gesture = HotkeyGesture(now: { [unowned self] in clock }) { [unowned self] delay, action in
            timers.append((clock.addingTimeInterval(delay), action, false))
            let index = timers.count - 1
            return { [unowned self] in timers[index].cancelled = true }
        }
        gesture.onStart = { [unowned self] in events.append("start") }
        gesture.onStop = { [unowned self] in events.append("stop") }
        gesture.onCancel = { [unowned self] in events.append("cancel") }
        gesture.onLock = { [unowned self] in events.append("lock") }
    }

    private func advance(_ seconds: TimeInterval) {
        clock = clock.addingTimeInterval(seconds)
        for index in timers.indices where !timers[index].cancelled && timers[index].fireAt <= clock {
            timers[index].cancelled = true
            timers[index].action()
        }
    }

    private func press(isRepeat: Bool = false) { gesture.setPressed(true, isRepeat: isRepeat) }
    private func release() { gesture.setPressed(false, isRepeat: false) }

    func testHoldingPastTheThresholdRecordsThenStops() {
        press()
        advance(0.4)
        release()
        advance(1)
        XCTAssertEqual(events, ["start", "stop"])
    }

    func testALoneQuickTapIsCancelledWhenTheDoubleTapWindowCloses() {
        press()
        advance(0.1)
        release()
        advance(0.49)
        XCTAssertEqual(events, ["start"], "the cancel waits for a possible second tap")
        advance(0.02)
        XCTAssertEqual(events, ["start", "cancel"])
    }

    func testDoubleTapLocksHandsFreeUntilTheNextPress() {
        press(); advance(0.1); release(); advance(0.1)
        press()
        XCTAssertEqual(events, ["start", "lock"])
        release()
        advance(5)
        XCTAssertEqual(events, ["start", "lock"], "releasing or waiting does not end a locked session")

        press()
        release()
        advance(1)
        XCTAssertEqual(events, ["start", "lock", "stop"])
    }

    func testASecondTapAfterTheWindowStartsAFreshSession() {
        press(); advance(0.1); release()
        advance(0.6)
        press()
        XCTAssertEqual(events, ["start", "cancel", "start"])
    }

    func testKeyRepeatAndDuplicateEdgesAreIgnored() {
        press()
        press(isRepeat: true)
        press()
        advance(0.5)
        release()
        release()
        XCTAssertEqual(events, ["start", "stop"])
    }

    func testResetDropsAPendingCancel() {
        press(); advance(0.1); release()
        gesture.reset()
        advance(1)
        XCTAssertEqual(events, ["start"])
        XCTAssertTrue(timers.allSatisfy { $0.cancelled })
    }
}
