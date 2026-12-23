import os, sys, time, traceback
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).parent.resolve()
os.chdir(root / "runtime")
from launch import build_window

with patch("ashare.SinaGateway.connect"), patch("market_data.Recorder.sync"):
    app, w = build_window()
errors = []


def trap(*args):
    errors.append(args)
    traceback.print_exception(*args)


sys.excepthook = trap
d = w.desk
a = w.analysis


def wait(pred, t=30):
    start = time.monotonic()
    while not pred():
        app.processEvents()
        time.sleep(0.04)
        if time.monotonic() - start > t or errors:
            raise AssertionError(
                (
                    d.notice.text(),
                    d.events.toPlainText()[-350:],
                    a.summary.text(),
                    errors,
                )
            )


def jobs():
    wait(lambda: not d.jobs)


try:
    d.reveal()
    app.processEvents()
    print(len(d.universe))
    assert len(d.universe) > 5000
    d.search.setText("gzmt")
    assert any(x["code"] == "600519" for x in d.rows)
    d.search.setText("贵州茅台")
    assert len(d.rows) == 1
    d.t.selectRow(0)
    d.finance()
    jobs()
    assert d.ft.rowCount()
    print("finance", d.ft.rowCount())
    for i in range(1,4):
        d.sheet.setCurrentIndex(i)
        d.fetch_fin()
        jobs()
        print(d.sheet.currentText(),d.ft.rowCount())
        assert d.ft.rowCount()>0
    d.page.setCurrentIndex(1)
    jobs()
    assert d.st.rowCount() > 40
    d.st.selectRow(0)
    d.members()
    jobs()
    print("member", len(d.rows))
    assert d.rows
    d.clear()
    d.sort.setCurrentIndex(4)
    app.processEvents()
    d.grab().scaledToWidth(920).save("/tmp/desk-market.png")
    d.page.setCurrentIndex(3)
    d.backtest()
    jobs()
    assert "训练" in d.output.toPlainText()
    d.grab().scaledToWidth(920).save("/tmp/desk-research.png")
    d.page.setCurrentIndex(4)
    app.processEvents()
    d.grab().scaledToWidth(920).save("/tmp/desk-trade.png")
    a.open_selected()
    for mode in range(9):
        a.mode.setCurrentIndex(mode)
        a.adjust.setCurrentIndex(mode % 3 if mode != 2 else 0)
        a.update_data()
        wait(lambda: a.key is not None, 10)
        print(mode, a.price_label, len(a.bars), a.bars[-1].close_price)
        assert len(a.bars) > 4
        if mode == 4:
            a.grab().scaledToWidth(860).save("/tmp/desk-chart.png")
    assert not errors
    print("PASS")
finally:
    w.desk.timer.stop()
    w.desk.tray.hide()
    w.analysis.hide()
    w.desk.hide()
    w.main_engine.close()
