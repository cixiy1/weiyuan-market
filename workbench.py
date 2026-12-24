"""Shared desktop controls."""

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

STYLE = """
QWidget {background:#10171f;color:#e4edf4;font-family:'PingFang SC';font-size:13px;}
QLabel {background:transparent;}
QLabel#brand {font-size:21px;font-weight:650;letter-spacing:1px;}
QLabel#title {font-size:15px;font-weight:600;color:#b7dcfa;}
QLabel#muted {color:#95aabd;font-size:12px;}
QLabel#money {font-size:17px;font-weight:600;color:#eff6ff;}
QPushButton,QComboBox,QLineEdit,QSpinBox,QDoubleSpinBox {background:#1a2633;padding:6px 10px;border:1px solid #304052;border-radius:6px;}
QPushButton:hover {background:#293b4d;}
QPushButton:disabled {color:#65778b;}
QPushButton#primary {background:#66dfc4;color:#102625;font-weight:bold;border:1px solid #66dfc4;}
QPushButton#stop {background:#592e37;color:#ffc0c3;border:1px solid #945060;}
QTableWidget {background:#131e29;alternate-background-color:#16222e;selection-background-color:#224157;selection-color:#ffffff;border:1px solid #263747;border-radius:7px;outline:none;}
QHeaderView::section {color:#95aabd;background:#1a2836;border:none;padding:6px 2px;font-size:12px;}
QTabWidget::pane {border:none;}
QTabBar::tab {color:#90a6bb;padding:7px 16px;border-bottom:2px solid transparent;}
QTabBar::tab:selected {color:#68dfc5;border-bottom:2px solid #68dfc5;}
QCheckBox {spacing:6px;}
QToolTip {color:#fff;background:#243449;}
"""


def label(text, kind="muted"):
    w = W.QLabel(text)
    w.setObjectName(kind)
    return w


def style(w, name):
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


def button(text, func):
    b = W.QPushButton(text)
    b.clicked.connect(lambda: func())
    return b


def line(ph, width=115):
    w = W.QLineEdit()
    w.setPlaceholderText(ph)
    w.setMaximumWidth(width)
    return w


def combo(items):
    w = W.QComboBox()
    w.addItems(items)
    return w


def spin(value, maximum=999, decimals=0):
    w = W.QDoubleSpinBox() if decimals else W.QSpinBox()
    if decimals:
        w.setDecimals(decimals)
    w.setRange(0, maximum)
    w.setValue(value)
    return w


def row(parent, *controls):
    h = W.QHBoxLayout()
    for c in controls:
        if c is None:
            h.addStretch()
        else:
            h.addWidget(W.QLabel(c) if isinstance(c, str) else c)
    parent.addLayout(h)


def table():
    t = W.QTableWidget()
    t.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
    t.verticalHeader().setDefaultSectionSize(29)
    t.setAlternatingRowColors(True)
    t.verticalHeader().hide()
    t.setShowGrid(False)
    t.horizontalHeader().setMinimumSectionSize(42)
    t.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch)
    return t


def fill(t, headers, rows):
    t.setSortingEnabled(False)
    t.clearContents()
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setRowCount(len(rows))
    for i, values in enumerate(rows):
        for j, v in enumerate(values):
            item = W.QTableWidgetItem()
            if isinstance(v, float):
                v = round(v, 3)
            item.setData(C.Qt.ItemDataRole.DisplayRole, v if v is not None else "—")
            if headers[j] == "涨跌 %" and v:
                item.setForeground(G.QColor("#ff727e" if v > 0 else "#39d7aa"))
            t.setItem(i, j, item)
    t.horizontalHeader().setSortIndicator(-1, C.Qt.SortOrder.AscendingOrder)
