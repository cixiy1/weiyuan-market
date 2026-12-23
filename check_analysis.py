from launch import build_window
import time, sys

app, w = build_window()
errors = []


def trap(*args):
    errors.append(args)
    sys.__excepthook__(*args)


sys.excepthook = trap


def wait(n):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.05)


try:
    a = w.analysis
    a.open_selected()
    wait(30)
    for i in range(3):
        a.mode.setCurrentIndex(i)
        a.overlay.setCurrentIndex(i % 2)
        a.signal.setCurrentIndex(i)
        a.update_data()
        wait(5)
        print(a.summary.text(), a.footer.text(), len(a.bars))
        assert len(a.bars) > 50
        a.grab().scaledToWidth(850).save(f"/tmp/veighna-chart-{i}.png")
    for code in a.gateway.codes:
        a.code.setCurrentText(code)
        a.update_data()
        assert a.bars[-1].symbol == code
    from PySide6.QtWidgets import QPushButton

    for _ in range(200):
        if w.recorder.changed >= 2 * len(a.gateway.codes):
            break
        wait(1)
    before = w.recorder.changed
    assert before >= 2 * len(a.gateway.codes)
    next(b for b in a.findChildren(QPushButton) if b.text() == "同步历史").click()
    for _ in range(300):
        if w.recorder.changed >= before + 2 * len(a.gateway.codes):
            break
        wait(1)
    assert w.recorder.changed >= before + 2 * len(a.gateway.codes)
    assert not w.recorder.faults
    assert not errors
    print(w.recorder.count, w.recorder.changed, w.recorder.status)
    assert w.recorder.count >= 4
finally:
    a.hide()
    w.main_engine.close()
