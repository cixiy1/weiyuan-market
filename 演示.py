import os, sys, time, json, shutil, tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
out = root / "功能演示" / "画面"
out.mkdir(parents=True, exist_ok=True)
tmp = tempfile.TemporaryDirectory()
runtime = Path(tmp.name) / "runtime" / ".vntrader"
source = root / "runtime" / ".vntrader" / "research"
if not (source / "market.json").exists():
    raise SystemExit("请先运行研究台并刷新全市场。")
shutil.copytree(source, runtime / "research")
sys.argv.append("--self-check")
os.environ["VEIGHNA_TEST_HOME"] = tmp.name
from launch import build_window
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G

app, w = build_window()
d = w.desk
a = w.analysis
frames = []


def pump(t):
    until = time.monotonic() + t
    while time.monotonic() < until:
        app.processEvents()
        time.sleep(0.025)


def wait(fn, seconds=20):
    end = time.monotonic() + seconds
    while not fn() and time.monotonic() < end:
        pump(0.08)
    return fn()


def jobs():
    return wait(lambda: not d.jobs)


def show(title, detail, win=d, focus=None):
    win.showNormal()
    win.raise_()
    win.activateWindow()
    win.resize(1290, 764)
    win.move(170, 110)
    pump(0.32)
    if focus:
        focus.setFocus()
    pump(0.2)
    idx = len(frames) + 1
    path = out / f"{idx:02}.png"
    pix = win.grab()
    pix.scaledToWidth(1760, C.Qt.TransformationMode.SmoothTransformation).save(
        str(path)
    )
    frames.append([title, detail])
    (out.parent / "steps.json").write_text(json.dumps(frames, ensure_ascii=False))
    print(idx, title, detail, flush=True)
    pump(2.4)


try:
    d.reveal()
    d.clear()
    d.sort.setCurrentIndex(0)
    show(
        "查看全市场",
        "市场与选股汇总了 "
        + str(len(d.universe))
        + " 只股票。右上角显示快照抓取时间，点「刷新全市场」更新。",
    )
    d.minpct.setText("1")
    d.maxpe.setText("30")
    d.amount.setText("5")
    d.sort.setCurrentIndex(4)
    d.filter()
    show(
        "按条件选股",
        f"设涨幅至少 1%、正市盈率不超过 30、成交额至少 5 亿元。这次筛出 {len(d.rows)} 只，再按多因子分数排序。",
        focus=d.minpct,
    )
    d.clear()
    d.page.setCurrentIndex(1)
    jobs()
    if d.st.rowCount():
        d.st.selectRow(0)
        name = d.st.item(0, 0).text()
        show(
            "从行业看个股",
            f"选中「{name}」，点「查看成分股」即可把选股范围缩小到这个板块。切换下拉菜单还可以看概念板块。",
        )
        d.members()
        jobs()
        if d.rows and d.member:
            show(
                "查看板块成分",
                f"当前有 {len(d.rows)} 只成分股。点「清空」即可回到全市场。",
            )
    d.page.setCurrentIndex(0)
    d.clear()
    for q in ["g", "gz", "gzm", "gzmt"]:
        d.search.setText(q)
        pump(0.22)
    d.t.selectRow(0)
    assert d.selected() == "600519"
    show(
        "用拼音查股票",
        "输入贵州茅台的首字母 gzmt，选中 600519。下方可以打开图表、查看财务或设置提醒。",
        focus=d.search,
    )
    d.finance()
    jobs()
    if d.ft.rowCount():
        show(
            "看财务指标",
            "在同一张表里比较各报告期的营收、归母净利润、同比增速和净资产收益率。",
        )
    d.sheet.setCurrentIndex(3)
    d.fetch_fin()
    jobs()
    if d.ft.rowCount():
        show(
            "切换现金流量表",
            "通过下拉菜单切换三张财务报表。这里可以对照经营、投资和筹资现金流净额，单位为亿元。",
        )
    wait(lambda: w.recorder.changed >= 8)
    d.page.setCurrentIndex(0)
    a.open_selected()
    for mode, adj, ov, signal, title, detail in [
        (
            0,
            1,
            0,
            0,
            "查看前复权日线",
            "上图显示日 K 和 5、10、20 日均线，中间是成交量，下方是 MACD。滚轮缩放，移动指针查看各日数值。",
        ),
        (
            5,
            0,
            1,
            1,
            "切换到 5 分钟 K 线",
            "把周期切换为 5 分钟，主图选布林带，副图选 KDJ。图表使用本机已同步的分钟线聚合。",
        ),
        (
            2,
            0,
            0,
            2,
            "查看最近交易日分时",
            "蓝线是分时价格，黄线是累计成交均价，下方显示 RSI。现在是休市时间，展示的是已收盘数据。",
        ),
    ]:
        a.mode.setCurrentIndex(mode)
        a.adjust.setCurrentIndex(adj)
        a.overlay.setCurrentIndex(ov)
        a.signal.setCurrentIndex(signal)
        a.update_data()
        if wait(lambda: a.key is not None and bool(a.bars), 12):
            show(title, detail, a)
    a.hide()
    d.page.setCurrentIndex(3)
    d.backtest()
    jobs()
    if "训练" in d.output.toPlainText():
        d.notice.setText("已生成自选组合研究报告  ·  历史模拟")
        show(
            "回测四只示例股",
            "用 5 日和 20 日均线跑组合回测。下方报告列出区间收益和最大回撤，并单独展示留出样本的结果。",
        )
        d.output.verticalScrollBar().setValue(
            d.output.verticalScrollBar().maximum() // 2
        )
        show(
            "检验参数和模型",
            "用前 70% 的数据比较 16 组参数，后 30% 做验证。机器学习部分可对照模型误差与零收益基线。",
        )
    d.page.setCurrentIndex(4)
    t = d.quotes.get("600519")
    if t:
        d.price.setValue(round(t.last_price * 1.02, 2))
        d.alert()
    d.notice.setText("隔离演示账户  ·  未提交任何委托")
    show(
        "模拟账户与提醒",
        "初始模拟资产 100 万元。这里仅在临时演示账户设置了价格提醒，没有提交委托。底部可以调整仓位和风险参数。",
    )
    d.page.setCurrentIndex(5)
    d.summary()
    d.notice.setText("按公开快照生成  ·  演示数据独立保存")
    show(
        "收盘复盘与备份",
        "这里可以生成涨跌榜、成交额和换手率报告，也能核对缺失数据、备份数据库和设置默认首页。",
    )
finally:
    d.timer.stop()
    d.tray.hide()
    a.hide()
    d.hide()
    w.main_engine.close()
    os.chdir(root)
