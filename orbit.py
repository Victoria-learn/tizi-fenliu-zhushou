"""Interactive, resolution-independent orbital view of the client's app rules."""
import math
import time
import winreg
from fnmatch import fnmatch
from pathlib import Path
from random import Random

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal, QFileInfo
from PySide6.QtGui import (QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient, QLinearGradient)
from PySide6.QtWidgets import QWidget, QFileIconProvider, QToolTip

from galaxy import Galaxies, project
from routing import LABELS, compatible, route_label

ART = Path(__file__).parent / "art"
MODES = tuple(LABELS)
COLORS = ("#85dcff", "#ffcb84", "#c1abff")
NOTES = ("使用本机网络", "通过所选策略组连接", "仅虚拟网卡流量走代理")
CENTER = Qt.AlignmentFlag.AlignCenter
NO_PEN = Qt.PenStyle.NoPen


def color(hex_code, alpha):
    value = QColor(hex_code)
    value.setAlpha(alpha)
    return value


def font(size, bold=False):
    value = QFont("Microsoft YaHei UI")
    value.setPixelSize(size)
    value.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return value


def installed_packages():
    # WindowsApps does not allow enumerating its root, but installed packages
    # for the current user are listed by full name in the app repository.
    path = r"SOFTWARE\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def application_icon(row, packages):
    """Use the app's own Windows icon. Never launch a dropped program."""
    target = Path(row["detail"])
    if "*" in str(target):
        package = next((name for name in packages if fnmatch(name, target.name)), None)
        if not package:
            return QIcon()
        target = target.parent / package / "app"
    if target.is_dir():
        candidates = list(target.glob("*.exe"))
        candidates.sort(key=lambda p: (p.stem.lower() != row["name"].lower(),
                                       p.stem.lower() not in row["name"].lower(), len(p.name)))
        target = next((p for p in candidates if p.stem.lower() not in
                       ("update", "uninstall", "squirrel", "unins000")), None)
    if not target or not target.is_file():
        return QIcon()
    # Snapshot the Shell icon once. Painting a live Windows icon would query
    # the Shell again for every change in apparent size along the orbit.
    icon = QFileIconProvider().icon(QFileInfo(str(target)))
    return QIcon(icon.pixmap(72, 72))


class OrbitView(QWidget):
    picked = Signal(str)
    filesDropped = Signal(list, str)
    moved = Signal(int, str)
    inspectApp = Signal(int, object)
    showList = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.space = QPixmap(str(ART / "space.png"))
        random = Random(146)
        self.nearStars = [(random.random(), random.random(), random.uniform(.4, 1.6))
                          for _ in range(112)]
        self.atlas = QImage(str(ART / "fallback.png"))
        self.renderer = None
        self.frameKey = None
        self.renderError = ""
        self.layer = None
        self.orbits = []
        self.rows = []
        self.icons = []
        self.systems = [[], [], []]
        self.hits = []
        self.labels = {}
        self.previous = {}
        self.transfer = None
        self.resetMouse()
        self.pitch = self.yaw = self.phase = 0.
        self.last = time.monotonic()
        self.paused = False
        self.timer = QTimer(self, interval=33)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.advance)

    def setRows(self, rows, icons):
        old = [(r["match"], r["mode"]) for r in self.rows]
        new = [(r["match"], r["mode"]) for r in rows]
        self.previous.clear()
        if self.isVisible() and not self.paused and old != new:
            for point, _, _, index in self.hits:
                if index is not None:
                    self.previous[self.rows[index]["match"]] = point
            if self.transfer:
                key, point = self.transfer
                self.previous[key] = point
            self.started = time.monotonic()
        self.transfer = None
        self.rows, self.icons = rows, icons
        self.systems = [[i for i, row in enumerate(rows) if row["mode"] == mode] for mode in MODES]
        self.hits.clear()
        self.labels.clear()
        self.resetMouse()
        self.layer = None
        self.update()

    def advance(self):
        now = time.monotonic()
        dt = min(.1, now-self.last)
        self.last = now
        if self.window().isMinimized():
            return
        interval = 33 if self.window().isActiveWindow() else 100
        if self.timer.interval() != interval:
            self.timer.setInterval(interval)
        if self.previous:
            self.update()
        if self.paused or self.rotating or self.external:
            return
        if self.hover is None and self.held is None and self.isEnabled():
            self.phase += dt
            self.update()

    def showEvent(self, event):
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()

    def resizeEvent(self, event):
        self.previous.clear()
        self.layer = None

    def resetView(self):
        self.pitch = self.yaw = 0.
        self.layer = None
        self.resetMouse()

    def geometryFor(self, lane):
        width = (self.width() - 24) / 3
        height = self.height() - 103
        radius = min(width * .389, (height - 77) / 2)
        origin = QPointF(12 + (lane + .5) * width, height * .5 - 4)
        return origin, radius

    def position(self, lane, angle, scale=1.):
        origin, radius = self.geometryFor(lane)
        x, y, depth = project(angle, scale, lane, self.pitch, self.yaw)
        return origin + QPointF(x, y) * radius, depth

    def galaxyFrame(self):
        if self.renderError:
            return
        radius = self.geometryFor(0)[1]
        size = min(640, max(256, round(radius * 2.65 * self.devicePixelRatioF())))
        key = (size, self.phase, self.pitch, self.yaw)
        if key == self.frameKey:
            return
        try:
            if not self.renderer:
                self.renderer = Galaxies()
            self.atlas = self.renderer.render(*key)
            self.frameKey = key
        except Exception as error:
            # A remote desktop session may only provide Windows OpenGL 1.1.
            self.renderError = str(error) or type(error).__name__
            self.renderer = None

    def drawScene(self):
        ratio = self.devicePixelRatioF()
        self.layer = QPixmap(self.size() * ratio)
        self.layer.setDevicePixelRatio(ratio)
        p = QPainter(self.layer)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#070b14"))
        p.drawPixmap(self.rect(), self.space)
        shade = QLinearGradient(0, 0, 0, self.height())
        for pos, alpha in [(0, 196), (.23, 36), (.65, 30), (1, 226)]:
            shade.setColorAt(pos, color("#080c16", alpha))
        p.fillRect(self.rect(), shade)
        self.orbits.clear()
        for number, (u, v, depth) in enumerate(self.nearStars):
            x = (u*self.width() + depth*self.yaw*9) % self.width()
            y = (v*self.height() + depth*self.pitch*28) % self.height()
            spot = QPointF(x, y)
            p.setPen(NO_PEN)
            p.setBrush(color("#dfebff", int(depth*74)))
            p.drawEllipse(spot, .74*depth, .74*depth)
            if number % 13 == 0 and y < self.height()-88:
                flare = QRadialGradient(spot, 13)
                flare.setColorAt(0, color("#bbdeff", 136))
                flare.setColorAt(.16, color("#8bcaff", 43))
                flare.setColorAt(1, color("#7fb1fb", 0))
                p.setBrush(flare)
                p.drawEllipse(spot, 13, 13)
                p.setPen(QPen(color("#b3d9fd", 57), .7))
                p.drawLine(QPointF(x-9, y), QPointF(x+9, y))
                p.drawLine(QPointF(x, y-5), QPointF(x, y+5))
        for lane, members in enumerate(self.systems):
            origin, radius = self.geometryFor(lane)
            ink = COLORS[lane]
            glow = QRadialGradient(origin, radius * 1.44)
            glow.setColorAt(0, color(ink, 44))
            glow.setColorAt(.57, color(ink, 12))
            glow.setColorAt(1, color(ink, 0))
            p.setPen(NO_PEN)
            p.setBrush(glow)
            p.drawEllipse(origin, 1.44 * radius, 1.44 * radius)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for scale, alpha in [(.8, 55), (1, 106), (1.055, 48)]:
                outline = QPolygonF([self.position(lane, math.tau*i/144, scale)[0] for i in range(144)])
                pen = QPen(color(ink, alpha), .9)
                if scale > 1:
                    pen.setDashPattern([1.4, 5.5])
                    self.orbits.append(outline)
                p.setPen(pen)
                p.drawPolygon(outline)
            self.caption(p, origin.x(), lane, len(members))
        p.end()

    def caption(self, p, x, lane, count):
        ink = COLORS[lane]
        y = self.height() - 76
        title = LABELS[MODES[lane]]
        p.setFont(font(20, True))
        width = p.fontMetrics().horizontalAdvance(title)
        left = x - (width + 40) / 2
        p.setPen(QColor(ink))
        p.drawText(QRectF(left, y, width + 1, 30), CENTER, title)
        badge = QRectF(left + width + 10, y + 4, 30, 22)
        p.setPen(NO_PEN)
        p.setBrush(color(ink, 30))
        p.drawRoundedRect(badge, 11, 11)
        p.setFont(font(13, True))
        p.setPen(QColor(ink))
        p.drawText(badge, CENTER, str(count))
        p.setPen(QColor("#a7b3c9"))
        p.setFont(font(13))
        p.drawText(QRectF(x - 120, y + 32, 240, 23), CENTER, NOTES[lane])

    def paintEvent(self, event):
        if self.layer is None or self.layer.devicePixelRatio() != self.devicePixelRatioF():
            self.drawScene()
        self.galaxyFrame()
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self.layer)
        self.hits = []
        self.labels.clear()
        if self.previous:
            progress = min(1., (time.monotonic()-self.started)/.48)
            if self.paused or progress >= 1:
                self.previous.clear()
            else:
                ease = progress*progress*(3-2*progress)
        if self.dragging:
            self.drawTransfer(p)
        for lane, members in enumerate(self.systems):
            origin, radius = self.geometryFor(lane)
            ink = COLORS[lane]
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
            extent = radius * 1.14
            size = self.atlas.height()
            p.drawImage(QRectF(origin.x()-extent, origin.y()-extent, 2*extent, 2*extent),
                        self.atlas, QRectF(lane*size, 0, size, size))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            if self.target == lane:
                self.highlight(p, lane, origin)
            for k, scale in enumerate((.8, 1)):
                angle = lane * 4.3 + k * 2.5 + self.phase * (.18 - k * .07)
                point, _ = self.position(lane, angle, scale)
                p.setPen(NO_PEN)
                p.setBrush(color(ink, 46))
                p.drawEllipse(point, 4, 4)
                p.setBrush(QColor(ink))
                p.drawEllipse(point, 1.65, 1.65)
            limit = max(6, min(18, int(radius * math.tau / 78)))
            visible = members if len(members) <= limit else members[:limit-1] + [None]
            bodies = []
            for slot, index in enumerate(visible):
                angle = (-1.44, -1.07, -1.56)[lane] + self.phase * (.052 + .009 * lane) + self.yaw
                angle += math.tau * slot / len(visible)
                point, depth = self.position(lane, angle)
                size = min(24, max(16, radius * .14)) * depth
                if index is None:
                    label = "+" + str(len(members) - len(visible) + 1)
                elif self.dragging and self.held == index:
                    continue
                else:
                    row = self.rows[index]
                    label = row["name"]
                    if self.transfer and self.transfer[0] == row["match"]:
                        point = self.transfer[1]
                    elif row["match"] in self.previous:
                        start = self.previous[row["match"]]
                        point = start + (point-start)*ease
                bodies.append((point, size, label, index))
            occupied = [QRectF(pt.x()-s-2, pt.y()-s-2, 2*s+4, 2*s+4)
                        for pt, s, _, _ in bodies]
            for point, size, label, index in bodies:
                self.planet(p, point, size, lane, label, index)
                if index is not None:
                    self.drawName(p, point, size, lane, label, index, occupied)
        if self.dragging:
            self.planet(p, self.pointer, 25, MODES.index(self.rows[self.held]["mode"]),
                        self.rows[self.held]["name"], self.held, floating=True)
        p.end()

    def highlight(self, p, lane, origin):
        ink = COLORS[lane]
        dropping = self.dragging or self.external
        p.setBrush(color(ink, 18 if dropping else 7))
        p.setPen(QPen(color(ink, 60), 5 if dropping else 2))
        p.drawPolygon(self.orbits[lane])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color(ink, 212 if dropping else 120), 1.3))
        p.drawPolygon(self.orbits[lane])
        if dropping:
            same = self.dragging and self.rows[self.held]["mode"] == MODES[lane]
            text = "保留当前出口" if same else "松开 · " + LABELS[MODES[lane]]
            p.setBrush(color("#080e1a", 230))
            box = QRectF(origin.x()-72, self.height()-117, 144, 32)
            p.drawRoundedRect(box, 16, 16)
            p.setFont(font(14, True))
            p.setPen(QColor(ink))
            p.drawText(box, CENTER, text)

    def drawTransfer(self, p):
        source = MODES.index(self.rows[self.held]["mode"])
        ink = COLORS[self.target] if self.target is not None else COLORS[source]
        path = QPainterPath(self.start)
        arc = (self.start+self.pointer)*.5
        arc.setY(max(15, arc.y()-abs(self.pointer.x()-self.start.x())*.25))
        path.quadTo(arc, self.pointer)
        trail = QLinearGradient(self.start, self.pointer)
        trail.setColorAt(0, color(COLORS[source], 68))
        trail.setColorAt(1, color(ink, 235))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(trail, 1.6, Qt.PenStyle.DashLine))
        p.drawPath(path)

    def planet(self, p, point, size, lane, label, index, floating=False):
        ink = COLORS[lane]
        focused = index is not None and (index == self.hover or floating)
        if focused:
            size += 3
        x, y = point.x(), point.y()
        p.setPen(NO_PEN)
        p.setBrush(color(ink, 52 if focused else 20))
        p.drawEllipse(point, size + 4, size + 4)
        origin = self.geometryFor(lane)[0]
        delta = origin-point
        towardLight = delta/max(1, math.hypot(delta.x(), delta.y()))
        surface = QRadialGradient(point + towardLight*size*.98, size*1.94)
        surface.setColorAt(0, color(ink, 218))
        surface.setColorAt(.16, QColor("#435169"))
        surface.setColorAt(.54, QColor("#192434"))
        surface.setColorAt(1, QColor("#070c15"))
        p.setBrush(surface)
        p.setPen(QPen(color(ink, 240 if focused else 155), 1.6 if focused else 1))
        p.drawEllipse(point, size, size)
        icon = self.icons[index] if index is not None else QIcon()
        if icon.isNull():
            p.setFont(font(14, True))
            p.setPen(QColor("white"))
            p.drawText(QRectF(x-size, y-size, size*2, size*2), CENTER,
                       label if index is None else label[:1].upper())
        else:
            half = round(size * .65)
            icon.paint(p, round(x)-half, round(y)-half, half*2, half*2)
        if index is not None and compatible(self.rows[index]):
            badge = QRectF(x+size*.32, y+size*.35, 19, 13)
            p.setPen(NO_PEN)
            p.setBrush(QColor(COLORS[0]))
            p.drawRoundedRect(badge, 5, 5)
            p.setPen(QColor("#09182a"))
            p.setFont(font(10, True))
            p.drawText(badge, CENTER, "v4")
        if not floating:
            self.hits.append((point, size + 5, lane, index))

    def drawName(self, p, point, size, lane, label, index, occupied):
        # Prefer a centered label below the icon, sliding it or placing it above
        # when the inclined orbit would otherwise hide another application's icon.
        focused = index == self.hover
        p.setFont(font(12 if self.width() < 1200 else 13, True))
        metrics = p.fontMetrics()
        x, y = point.x(), point.y()
        column = self.width()/3
        desired = min(metrics.horizontalAdvance(label)+12, int(column*.42))
        box = None
        for top in (y+size+4, y-size-24):
            if top < 0 or top+20 > self.height()-82:
                continue
            left, right = lane*column+3, (lane+1)*column-3
            for rect in occupied:
                if rect.top() >= top+20 or rect.bottom() <= top:
                    continue
                if rect.center().x() < x:
                    left = max(left, rect.right()+3)
                else:
                    right = min(right, rect.left()-3)
            width = min(desired, right-left)
            if width < min(39, desired) or x < left or x > right:
                continue
            if not box or width > box.width():
                box = QRectF(max(left, min(right-width, x-width/2)), top, width, 20)
            if width == desired:
                break
        if not box:
            # When icons align vertically, use the horizontal space beside them.
            for start, end in ((x+size+5, (lane+1)*column-3), (lane*column+3, x-size-5)):
                width = min(desired, end-start)
                if width < min(desired, 42):
                    continue
                side = QRectF(start if start > x else end-width, y-10, width, 20)
                if not any(side.intersects(rect) for rect in occupied):
                    box = side
                    break
            if not box:
                return
        self.labels[index] = box
        occupied.append(box)
        text = metrics.elidedText(label, Qt.TextElideMode.ElideRight, int(box.width()-10))
        p.setBrush(color("#070d18", 221 if focused else 175))
        p.setPen(NO_PEN)
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor(COLORS[lane] if focused else "#ecf2ff"))
        p.drawText(box, CENTER, text)

    def laneAt(self, pos):
        if not self.rect().contains(pos.toPoint()):
            return None
        return min(2, int(pos.x() * 3 / self.width()))

    def hit(self, pos):
        for point, size, lane, index in self.hits:
            if math.hypot(point.x()-pos.x(), point.y()-pos.y()) <= size:
                return lane, index
        for index, rect in self.labels.items():
            if rect.contains(pos):
                return MODES.index(self.rows[index]["mode"]), index
        return None

    def starAt(self, pos):
        lane = self.laneAt(pos)
        if lane is None:
            return None
        origin, radius = self.geometryFor(lane)
        if math.hypot(pos.x()-origin.x(), pos.y()-origin.y()) <= radius*.48 or pos.y() > self.height()-85:
            return lane
        return None

    def resetMouse(self):
        self.hover = self.target = self.held = self.pressedStar = None
        self.external = self.dragging = self.rotating = False
        self.cameraStart = None
        self.unsetCursor()
        QToolTip.hideText()
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.cameraStart is not None:
            delta = pos - self.start
            if self.rotating or delta.manhattanLength() >= 6:
                self.rotating = True
                self.target = self.hover = None
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.yaw = self.cameraStart[0] + delta.x() / 150
                self.pitch = min(.36, max(-.76, self.cameraStart[1] + delta.y()/220))
                self.layer = None
                self.update()
            return
        if self.held is not None:
            if self.dragging or (pos-self.start).manhattanLength() >= 6:
                self.dragging = True
                self.pointer = pos
                self.target = self.laneAt(pos)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                QToolTip.hideText()
                self.update()
            return
        found = self.hit(pos)
        self.hover = found[1] if found else None
        self.target = None if found else self.starAt(pos)
        self.setCursor(Qt.CursorShape.PointingHandCursor if found or self.target is not None else Qt.CursorShape.OpenHandCursor)
        if self.hover is not None:
            row = self.rows[self.hover]
            hint = row["name"] + "   ·   " + (row["group"] or route_label(row)) + "\n" + row["detail"]
        elif found:
            hint = "查看此出口的全部应用"
        elif self.target is not None:
            hint = "点击添加应用到「" + LABELS[MODES[self.target]] + "」"
        else:
            hint = ""
        self.setToolTip(hint)
        self.update()

    def leaveEvent(self, event):
        if self.held is None and self.cameraStart is None:
            self.resetMouse()

    def mousePressEvent(self, event):
        pos = event.position()
        found = self.hit(pos)
        if found:
            lane, index = found
            if index is None:
                self.showList.emit(MODES[lane])
            elif event.button() == Qt.MouseButton.RightButton:
                self.inspectApp.emit(index, event.globalPosition().toPoint())
            elif event.button() == Qt.MouseButton.LeftButton:
                self.held, self.start = index, pos
        elif event.button() == Qt.MouseButton.LeftButton:
            self.pressedStar = self.starAt(pos)
            self.start = pos
            self.cameraStart = self.yaw, self.pitch

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        held, dragged, star = self.held, self.dragging, self.pressedStar
        rotated = self.rotating
        pos = event.position()
        lane = self.laneAt(pos)
        self.resetMouse()
        if held is not None:
            if not dragged:
                self.inspectApp.emit(held, event.globalPosition().toPoint())
            elif lane is not None and MODES[lane] != self.rows[held]["mode"]:
                self.transfer = self.rows[held]["match"], pos
                self.moved.emit(held, MODES[lane])
        elif not rotated and star is not None and self.starAt(pos) == star:
            self.picked.emit(MODES[star])

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            self.external = True
            self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        self.target = self.laneAt(event.position())
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.update()

    def dragLeaveEvent(self, event):
        self.resetMouse()

    def dropEvent(self, event):
        lane = self.laneAt(event.position())
        self.resetMouse()
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths and lane is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.filesDropped.emit(paths, MODES[lane])
