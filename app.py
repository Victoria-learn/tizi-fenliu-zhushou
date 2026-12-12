import ctypes
import sys
import threading
from pathlib import Path

import pythoncom
from PySide6.QtCore import Qt, Signal, QSize, QPointF, QRectF
from PySide6.QtGui import (QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF,
                           QKeySequence, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from clients import Client, NAMES, DISK_NOTICE, SPARKLE, initial_client, choose
from shortcuts import resolve
from routing import LABELS, V4_LABEL, compatible, route_label
from orbit import OrbitView, MODES, COLORS, application_icon, installed_packages

STYLE = """
QWidget { color: #eef2ff; font: 14px 'Microsoft YaHei UI'; }
QWidget#main {background:#080c16;}
QFrame#head {background:#0d1220; border-bottom:1px solid #222939;}
QFrame#foot {background:#0c111d; border-top:1px solid #222939;}
QLabel#title {font-size:20px; font-weight:700;}
QLabel#muted {color:#a1aec5; font-size:13px;}
QLabel#notice {color:#b4c2da; font-size:13px;}
QPushButton, QComboBox {background:#151c2a; border:1px solid #2b3548;
border-radius:9px; padding:0 13px; min-height:34px;}
QPushButton:hover, QComboBox:hover {background:#202b40; border-color:#495a78;}
QPushButton:pressed {background:#33415a;}
QPushButton:disabled, QComboBox:disabled {color:#667388;}
QPushButton#bare {background:transparent; border:0; padding:0 7px; color:#b5c2da;}
QPushButton#bare:hover {background:#202a3c; color:white;}
QPushButton#primary {background:#c3d8ff; color:#0d1d38; border:none; font-weight:600; padding:0 18px;}
QPushButton#primary:hover {background:#e1ebff;}
QPushButton#primary:disabled {background:#7183a4;}
QPushButton::menu-indicator {width:0;}
QFrame#views {background:#111725; border:1px solid #232d3e; border-radius:11px;}
QPushButton#tab {background:transparent; color:#a0adc5; border:0; min-height:30px; border-radius:7px;}
QPushButton#tab:checked {color:#f5f8ff; background:#2a354b;}
QPushButton#tab:hover:!checked {background:#1a2232;}
QComboBox {padding-left:12px; padding-right:31px;}
QComboBox::drop-down {width:0; border:none;}
QMenu, QComboBox QAbstractItemView, QToolTip {background:#182133; border:1px solid #35435a;
padding:5px; color:#edf2ff; selection-background-color:#344565; outline:none;}
QMenu::item {padding:9px 24px 9px 14px; border-radius:5px;}
QMenu::item:selected {background:#304261;}
QMenu::item:disabled {color:#a8bddb;}
QMenu::separator {background:#35435a; height:1px; margin:5px;}
QComboBox QAbstractItemView::item {min-height:31px; padding-left:6px;}
QTableWidget {background:#0e1421; alternate-background-color:#111927; border:1px solid #263043;
border-radius:10px; outline:0; selection-background-color:#2b4164; selection-color:white;}
QTableWidget::item {padding:0 10px; border:none;}
QHeaderView::section {background:#192233; color:#a9b8d0; border:0; padding:10px 14px;}
QScrollBar:vertical {background:#101725; width:10px;}
QScrollBar::handle:vertical {background:#404e65; min-height:20px; border-radius:5px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
"""


def glyph(name, ink="#c3cee4"):
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(4, 4)
    p.setPen(QPen(QColor(ink), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    def line(*coords):
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in coords]))
    if name in ("logo", "orbit"):
        p.translate(12, 12)
        p.rotate(-32)
        p.drawEllipse(QPointF(), 10.7, 4.6)
        p.setBrush(QColor("#a6ccff" if name == "logo" else ink))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(), 5, 5)
        p.setBrush(QColor("#f7d4a4"))
        p.drawEllipse(QPointF(6, -5), 2.2, 2.2)
    elif name == "folder":
        line((2, 19), (2, 5), (9, 5), (11, 8), (21, 8), (21, 19), (2, 19))
        line((2, 11), (21, 11))
    elif name == "list":
        for y in (5, 12, 19):
            line((3, y), (4, y))
            line((9, y), (21, y))
    elif name == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 35*16, 295*16)
        line((20, 3), (20, 9), (14, 9))
    elif name == "pause":
        for x in (8, 16):
            p.drawRoundedRect(QRectF(x-1, 5, 2, 14), 1, 1)
    elif name == "recenter":
        p.drawEllipse(QPointF(12, 12), 7, 7)
        p.drawEllipse(QPointF(12, 12), 1.5, 1.5)
        for _ in range(4):
            line((12, 2), (12, 6))
            p.translate(12, 12)
            p.rotate(90)
            p.translate(-12, -12)
    elif name == "play":
        line((7, 4), (19, 12), (7, 20), (7, 4))
    elif name == "plus":
        line((12, 4), (12, 20))
        line((4, 12), (20, 12))
    elif name == "cursor":
        line((3, 3), (9, 21), (12, 12), (21, 9), (3, 3))
        line((13, 13), (20, 20))
    elif name == "dot":
        p.setBrush(QColor(ink))
        p.drawEllipse(QPointF(12, 12), 4, 4)
    p.end()
    return QIcon(pixmap)


class Picker(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width()-17, self.height()/2)
        p.setPen(QPen(QColor("#afbed5"), 1.6))
        p.drawPolyline(QPolygonF([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)]))
        p.end()


def bar(parent, margins, spacing=10, name=""):
    frame = QFrame(objectName=name)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    parent.addWidget(frame)
    return layout


def button(layout, text, action=None, icon=None, kind="", tip=""):
    widget = QPushButton(text, objectName=kind)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if action:
        widget.clicked.connect(action)
    if icon:
        widget.setIcon(glyph(icon, "#122343" if kind == "primary" else "#ccd9f1"))
        widget.setIconSize(QSize(18, 18))
    if tip:
        widget.setToolTip(tip)
        widget.setAccessibleName(tip)
    layout.addWidget(widget)
    return widget


class Window(QWidget):
    completed = Signal(object, object, str)

    def __init__(self, client=None, files=()):
        super().__init__(objectName="main")
        self.client = client or Client(initial_client())
        self.pending = list(files)
        self.busy = False
        self.notice = ""
        self.rows = []
        self.icons = []
        self.completed.connect(self.finish)
        self.setWindowTitle("应用分流台 · " + self.client.name)
        self.setWindowIcon(glyph("logo"))
        self.setStyleSheet(STYLE)
        self.setMinimumSize(900, 595)
        desktop = self.screen().availableGeometry()
        self.resize(min(1390, int(desktop.width()*.92)), min(830, int(desktop.height()*.91)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = bar(layout, (26, 15, 26, 15), 10, "head")
        logo = QLabel()
        logo.setPixmap(glyph("logo").pixmap(36, 36))
        header.addWidget(logo)
        header.addWidget(QLabel("应用分流台", objectName="title"))
        header.addSpacing(15)
        self.clients = Picker()
        self.clients.setAccessibleName("代理客户端")
        self.clients.addItems(NAMES)
        self.clients.setCurrentText(self.client.name)
        self.clients.setFixedWidth(176)
        self.clients.textActivated.connect(self.switch)
        header.addWidget(self.clients)
        self.folderButton = button(header, "", self.folder, "folder", "bare", "选择客户端数据目录")
        header.addStretch()
        self.status = QLabel("正在连接…", objectName="muted")
        header.addWidget(self.status)
        header.addSpacing(10)
        button(header, "", self.refresh, "refresh", "bare", "刷新客户端状态和规则")
        tools = bar(layout, (28, 17, 28, 5), 12)
        views = QFrame(objectName="views")
        tabs = QHBoxLayout(views)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(2)
        tools.addWidget(views)
        self.mapButton = button(tabs, " 星系", lambda: self.view(False), "orbit", "tab")
        self.listButton = button(tabs, " 列表", lambda: self.view(True), "list", "tab")
        for tab in (self.mapButton, self.listButton):
            tab.setCheckable(True)
        self.pauseButton = button(tools, "", self.pause, "pause", "bare", "暂停公转")
        self.centerButton = button(tools, "", lambda: self.sky.resetView(), "recenter", "bare", "重置星系视角")
        self.total = QLabel(objectName="muted")
        tools.addWidget(self.total)
        tools.addStretch()
        tools.addWidget(QLabel("代理策略组", objectName="muted"))
        self.group = Picker()
        self.group.setAccessibleName("代理策略组")
        self.group.setFixedWidth(187)
        self.group.currentTextChanged.connect(self.group.setToolTip)
        tools.addWidget(self.group)
        self.addButton = button(tools, " 添加应用", icon="plus", kind="primary")
        self.addMenu = QMenu(self)
        for i, mode in enumerate(MODES):
            self.addMenu.addAction(glyph("dot", COLORS[i]), LABELS[mode],
                                   lambda checked=False, m=mode: self.pick(m))
        self.addV4 = self.addMenu.addAction(glyph("dot", COLORS[0]), V4_LABEL, lambda: self.pick("direct", True))
        self.addButton.setMenu(self.addMenu)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.sky = OrbitView()
        self.sky.picked.connect(self.pick)
        self.sky.filesDropped.connect(self.applyFiles)
        self.sky.inspectApp.connect(self.inspect)
        self.sky.moved.connect(lambda index, mode: self.edit(mode, [index]))
        self.sky.showList.connect(lambda mode: self.view(True, mode))
        self.stack.addWidget(self.sky)
        self.buildList()
        bottom = bar(layout, (28, 9, 24, 9), 10, "foot")
        pointer = QLabel()
        pointer.setPixmap(glyph("cursor").pixmap(17, 17))
        bottom.addWidget(pointer)
        self.feedback = QLabel(objectName="notice")
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        bottom.addWidget(self.feedback, 1)
        self.reapplyButton = button(bottom, "重新应用", self.reapply, kind="bare", tip="将当前规则重新加载到客户端")
        self.view(False)
        self.refresh()

    def buildList(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 13, 28, 16)
        self.tree = QTableWidget(0, 4)
        self.tree.setHorizontalHeaderLabels(["应用", "网络出口", "策略组", "匹配路径"])
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIconSize(QSize(24, 24))
        self.tree.setShowGrid(False)
        self.tree.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.tree.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.verticalHeader().hide()
        self.tree.verticalHeader().setDefaultSectionSize(46)
        for i, width in enumerate((240, 150, 195)):
            self.tree.setColumnWidth(i, width)
        layout.addWidget(self.tree)
        actions = bar(layout, (0, 8, 0, 0))
        self.filter = Picker()
        self.filter.addItems(["全部出口", *LABELS.values()])
        self.filter.currentIndexChanged.connect(self.filterList)
        actions.addWidget(self.filter)
        actions.addStretch()
        self.controls = []
        for i, mode in enumerate(MODES):
            item = button(actions, LABELS[mode], lambda checked=False, m=mode: self.edit(m))
            item.setIcon(glyph("dot", COLORS[i]))
            self.controls.append(item)
        self.v4Button = button(actions, V4_LABEL, lambda: self.edit("direct", ipv4=True),
                               tip="通过 IPv4 直连，快速拒绝不可用的公网 IPv6 请求")
        self.controls.append(self.v4Button)
        self.controls.append(button(actions, "恢复原规则", self.remove))
        self.tree.itemSelectionChanged.connect(self.selectionChanged)
        self.deleteKey = QShortcut(QKeySequence.StandardKey.Delete, page, activated=self.remove)
        self.stack.addWidget(page)
        self.selectionChanged()

    def view(self, listing, mode=None):
        self.stack.setCurrentIndex(int(listing))
        self.listButton.setChecked(listing)
        self.mapButton.setChecked(not listing)
        self.pauseButton.setVisible(not listing)
        self.centerButton.setVisible(not listing)
        self.filter.setCurrentIndex(MODES.index(mode)+1 if mode else 0)
        if not self.busy:
            self.hint()

    def hint(self):
        if self.pending:
            msg = f"已接收 {len(self.pending)} 个应用，点击星系或「添加应用」选择出口。"
        elif self.stack.currentIndex():
            msg = "按住 Ctrl 或 Shift 可多选应用，批量切换出口或恢复原规则。"
        else:
            msg = "把快捷方式或 EXE 拖到星系　·　拖动应用切换出口　·　拖动空白处旋转视角"
        self.feedback.setText(self.notice or msg)

    def pause(self):
        self.sky.paused = not self.sky.paused
        self.pauseButton.setIcon(glyph("play" if self.sky.paused else "pause"))
        self.pauseButton.setToolTip("继续公转" if self.sky.paused else "暂停公转")
        self.pauseButton.setAccessibleName(self.pauseButton.toolTip())

    def filterList(self):
        self.tree.clearSelection()
        value = self.filter.currentIndex()
        for i, row in enumerate(self.rows):
            self.tree.setRowHidden(i, bool(value and row["mode"] != MODES[value-1]))

    def selectionChanged(self):
        for control in self.controls:
            control.setEnabled(bool(self.tree.selectionModel().selectedRows()) and not self.busy)

    def inspect(self, index, point):
        row = self.rows[index]
        menu = QMenu(self)
        menu.addAction(row["name"] + "    ·    " + (row["group"] or route_label(row))).setEnabled(False)
        if compatible(row) and row.get("bypass_hosts"):
            menu.addAction(f'{len(row["bypass_hosts"])} 个目标地址绕过 TUN（所有应用）').setEnabled(False)
        menu.addSeparator()
        actions = [menu.addAction(glyph("dot", COLORS[i]), LABELS[m]) for i, m in enumerate(MODES)]
        v4 = menu.addAction(glyph("dot", COLORS[0]), V4_LABEL)
        v4.setVisible(self.client.name == SPARKLE)
        menu.addSeparator()
        restore = menu.addAction("恢复原规则")
        choice = menu.exec(point)
        self.sky.resetMouse()
        if choice == restore:
            self.remove([index])
        elif choice == v4:
            self.edit("direct", [index], ipv4=True)
        elif choice in actions:
            self.edit(MODES[actions.index(choice)], [index])
        menu.deleteLater()

    def switch(self, name):
        choose(name)
        self.client = Client(name)
        self.setWindowTitle("应用分流台 · " + name)
        self.status.setText("正在连接…")
        self.group.clear()
        self.display([])
        self.refresh()

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择 " + self.client.name + " 的数据目录")
        if path:
            choose(self.client.name, path)
            self.switch(self.client.name)

    def closeEvent(self, event):
        if self.busy:
            self.feedback.setText("正在与内核通信，请稍候再关闭。")
            event.ignore()

    def work(self, job, done, msg):
        if self.busy:
            return
        self.setBusy(True)
        self.feedback.setText(msg)

        def background():
            pythoncom.CoInitialize()
            try:
                self.completed.emit(done, job(), "")
            except Exception as exc:
                self.completed.emit(done, None, str(exc) or type(exc).__name__)
            finally:
                pythoncom.CoUninitialize()

        threading.Thread(target=background, daemon=True).start()

    def setBusy(self, busy):
        self.busy = busy
        for widget in (self.clients, self.folderButton, self.addButton, self.group, self.stack, self.reapplyButton):
            widget.setEnabled(not busy)
        self.selectionChanged()

    def finish(self, done, result, error):
        self.setBusy(False)
        if error:
            self.sky.transfer = None
            self.sky.update()
            self.feedback.setText(error)
        else:
            done(result)

    def refresh(self):
        def read():
            try:
                return self.client.read()
            except Exception as exc:
                return [], {}, [], False, False, str(exc)

        def finish(result):
            rows, cfg, groups, system, registered, error = result
            self.display(rows)
            old = self.group.currentText()
            self.group.clear()
            self.group.addItems(groups)
            default = next((g for g in groups if any(word in g.lower() for word in
                            ("手动切换", "节点选择", "proxy", "代理"))), groups[0] if groups else "")
            self.group.setCurrentText(old if old in groups else default)
            tun = (cfg.get("tun") or {}).get("enable", False)
            self.notice = ""
            if error:
                self.status.setText("未连接")
                self.notice = error
            elif self.client.pending:
                self.status.setText("配置文件模式")
                self.notice = DISK_NOTICE
            else:
                def state(label, on):
                    ink = "#78e1bc" if on else "#93a1bc"
                    return f'<span style="color:{ink}">●</span>&nbsp; {label} {"开" if on else "关"}'
                self.status.setText(state("系统代理", system) + "&nbsp;"*7 + state("TUN", tun))
                if cfg.get("mode") != "rule":
                    self.notice = "请在客户端切换到规则模式。"
                elif rows and not registered:
                    self.notice = "内核当前未加载自定义规则。点击「重新应用」以同步。"
                elif any(r["mode"] != "direct" and r["group"] not in groups for r in rows):
                    self.notice = "部分策略组在当前订阅中不可用，请重新选择。"
                elif not tun:
                    self.notice = "TUN 已关闭。只有进入客户端代理端口的应用连接才能分流。"
            self.hint()

        self.work(read, finish, "正在读取 " + self.client.name + " 状态…")

    def display(self, rows):
        self.addV4.setVisible(self.client.name == SPARKLE)
        self.v4Button.setVisible(self.client.name == SPARKLE)
        previous = {r["detail"]: icon for r, icon in zip(self.rows, self.icons) if not icon.isNull()}
        self.rows = rows
        packages = installed_packages() if any("*" in row["detail"] for row in rows) else []
        self.icons = [previous.get(row["detail"]) or application_icon(row, packages) for row in rows]
        self.sky.setRows(rows, self.icons)
        self.total.setText(f"{len(rows)} 个应用")
        self.tree.setRowCount(len(rows))
        for i, row in enumerate(rows):
            mode = row["mode"]
            for j, value in enumerate([row["name"], route_label(row), row["group"] or "—", row["detail"]]):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if j == 0:
                    item.setIcon(self.icons[i])
                if j == 1:
                    item.setForeground(QColor(COLORS[MODES.index(mode)]))
                self.tree.setItem(i, j, item)
        self.filterList()

    def pick(self, mode, ipv4=False):
        if self.busy:
            return
        files = self.pending or QFileDialog.getOpenFileNames(
            self, "选择应用 · " + (V4_LABEL if ipv4 else LABELS[mode]), "", "应用与快捷方式 (*.exe *.lnk)",
            options=QFileDialog.Option.DontResolveSymlinks)[0]
        if files:
            self.applyFiles(files, mode, ipv4)

    def applyFiles(self, files, mode, ipv4=False):
        group = self.group.currentText() if mode != "direct" else ""
        def apply():
            updates = []
            for file in files:
                try:
                    row = dict(resolve(file), mode=mode, group=group)
                    if ipv4:
                        row["ipv4"] = True
                    updates.append(row)
                except Exception as exc:
                    raise ValueError(f"{Path(file).name}　{exc}") from exc
            return self.client.write(updates)
        label = V4_LABEL if ipv4 else LABELS[mode]
        self.perform(apply, f"已将 {len(files)} 个应用设为{label}，新建连接生效。",
                     consume=files is self.pending)

    def selected(self):
        return [item.row() for item in self.tree.selectionModel().selectedRows()]

    def edit(self, mode, indices=None, ipv4=False):
        group = self.group.currentText() if mode != "direct" else ""
        updates = [dict(self.rows[i], mode=mode, group=group) for i in indices or self.selected()]
        for row in updates:
            if ipv4:
                row["ipv4"] = True
            else:
                row.pop("ipv4", None)
        if updates:
            self.perform(lambda: self.client.write(updates), "已切换到" + route_label(updates[0]) + "，新建连接生效。")

    def remove(self, indices=None):
        keys = [self.rows[i]["match"] for i in indices or self.selected()]
        if keys:
            self.perform(lambda: self.client.write([], keys), "已恢复所选应用原有的分流规则。")

    def reapply(self):
        if self.rows:
            self.perform(lambda: self.client.write([]), "已重新加载自定义规则。")
        else:
            self.refresh()

    def perform(self, job, msg, consume=False):
        def done(rows):
            self.display(rows)
            if consume:
                self.pending.clear()
            self.notice = DISK_NOTICE if self.client.pending else ""
            self.feedback.setText(self.notice or msg)
        self.work(job, done, "正在解析应用并加载分流规则…")


if __name__ == "__main__":
    ui = QApplication(sys.argv[:1])
    ui.setStyle("Fusion")
    window = Window(files=sys.argv[1:])
    # Match the native Windows title bar to the dark scene.
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(int(window.winId())), 20, ctypes.byref(ctypes.c_int(1)), 4)
    window.show()
    sys.exit(ui.exec())
