import sys, json, traceback, re
from pathlib import Path
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QListWidget, QListWidgetItem, QTabWidget, QGridLayout,
    QSpinBox, QDoubleSpinBox, QMessageBox, QSlider, QComboBox
)
from PyQt6.QtGui import QPainter, QPen, QColor, QPainterPath
from PyQt6.QtCore import QRectF
from .devices import discover
from . import astro_backend
from . import logitech_backend

ACCENT = "#a78bfa"
CYAN = "#42d9f5"
BG = "#090e18"
PANEL = "#111c2a"
TEXT = "#edf4ff"
MUTED = "#a7aec7"
CONFIG = Path.home() / ".config/a50-command-center"
EQ_FILE = CONFIG / "five-band-eq.json"
BALANCE_FILE = CONFIG / "game-chat-balance.json"
DEFAULTS = [
    {"hz": 80, "gain": 0.0},
    {"hz": 250, "gain": 0.0},
    {"hz": 1000, "gain": 0.0},
    {"hz": 4000, "gain": 0.0},
    {"hz": 12000, "gain": 0.0},
]


def load_eq():
    """Load a strict five-band local profile; migrate older variable-size files."""
    try:
        data = json.loads(EQ_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            valid = []
            for item in data:
                if isinstance(item, dict):
                    try:
                        valid.append({
                            "hz": max(20, min(20000, int(item.get("hz", 1000)))),
                            "gain": max(-20.0, min(20.0, float(item.get("gain", 0)))),
                        })
                    except (TypeError, ValueError):
                        continue
            valid.sort(key=lambda item: item["hz"])
            if len(valid) > 5:
                # Keep five points distributed across the old curve.
                indexes = [round(i * (len(valid)-1) / 4) for i in range(5)]
                valid = [valid[i] for i in indexes]
            elif len(valid) < 5:
                for default in DEFAULTS:
                    if len(valid) >= 5:
                        break
                    if all(abs(default["hz"] - item["hz"]) >= 10 for item in valid):
                        valid.append(dict(default))
                valid.sort(key=lambda item: item["hz"])
            if len(valid) == 5:
                return valid
    except Exception:
        pass
    return [dict(x) for x in DEFAULTS]


class EQCurveWidget(QWidget):
    """Five-band logarithmic EQ graph. The five control points are fixed in count."""
    pointsChanged = pyqtSignal()
    selectionChanged = pyqtSignal(int)
    COLORS = ["#c084fc", "#f472b6", "#fb923c", "#60a5fa", "#a3e635", "#67e8f9"]

    def __init__(self, points):
        super().__init__()
        self.points = [dict(x) for x in points]
        self.selected = 0 if self.points else -1
        self.dragging = False
        self.setMinimumHeight(330)
        self.setMouseTracking(True)

    def plot_rect(self):
        return self.rect().adjusted(58, 18, -22, -42)

    def hz_to_x(self, hz, r):
        import math
        return r.left() + (math.log10(max(20, min(20000, hz)) / 20) / 3.0) * r.width()

    def x_to_hz(self, x, r):
        import math
        t = max(0.0, min(1.0, (x-r.left()) / max(1, r.width())))
        return int(round(20 * (1000 ** t)))

    def gain_to_y(self, gain, r):
        return r.center().y() - (max(-20, min(20, gain)) / 20.0) * (r.height()/2)

    def y_to_gain(self, y, r):
        return round(max(-20.0, min(20.0, (r.center().y()-y) / max(1, r.height()/2) * 20)), 1)

    def set_selected_value(self, key, value):
        if self.selected < 0 or self.selected >= 5:
            return
        if key == "hz":
            # Keep the five frequency points ordered and distinct.
            ordered = sorted(self.points, key=lambda point: point["hz"])
            current = self.points[self.selected]
            position = ordered.index(current)
            low = 20 if position == 0 else ordered[position-1]["hz"] + 10
            high = 20000 if position == 4 else ordered[position+1]["hz"] - 10
            value = max(low, min(high, int(value)))
        else:
            value = max(-20.0, min(20.0, float(value)))
        self.points[self.selected][key] = value
        self.pointsChanged.emit(); self.update()

    def paintEvent(self, event):
        import math
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0b1420"))
        r = self.plot_rect()
        p.setPen(QPen(QColor("#203247"), 1))
        for db in (-20, -10, 0, 10, 20):
            y = self.gain_to_y(db, r); p.drawLine(int(r.left()), int(y), int(r.right()), int(y))
            p.setPen(QColor("#a7b4c8")); p.drawText(4, int(y+4), f"{db:+d} dB" if db else "0 dB"); p.setPen(QPen(QColor("#203247"), 1))
        ticks = [20,50,100,200,500,1000,2000,5000,10000,20000]
        for hz in ticks:
            x = self.hz_to_x(hz, r); p.drawLine(int(x), int(r.top()), int(x), int(r.bottom()))
            label = f"{hz//1000}k" if hz >= 1000 else str(hz)
            p.setPen(QColor("#91a2b8")); p.drawText(int(x-20), int(r.bottom()+20), 40, 18, Qt.AlignmentFlag.AlignHCenter, label); p.setPen(QPen(QColor("#203247"), 1))
        # Smooth monotone cubic interpolation: the response remains curved,
        # while every control point is an exact point on the drawn line.
        # X is already logarithmic because hz_to_x() uses log10 frequency.
        ordered = sorted((pt for pt in self.points
                          if isinstance(pt, dict) and "hz" in pt and "gain" in pt),
                         key=lambda pt: float(pt["hz"]))
        path = QPainterPath()
        if ordered:
            coords = [(self.hz_to_x(pt["hz"], r),
                       self.gain_to_y(pt["gain"], r)) for pt in ordered]
            # Merge duplicate/near-identical x positions to avoid zero-width
            # spline segments. Keep the last point at that frequency.
            clean = []
            for xy in coords:
                if clean and xy[0] - clean[-1][0] < 0.5:
                    clean[-1] = xy
                else:
                    clean.append(xy)
            coords = clean
            if len(coords) == 1:
                x0, y0 = coords[0]
                path.moveTo(r.left(), y0)
                path.lineTo(x0, y0)
                path.lineTo(r.right(), y0)
            else:
                xs = [v[0] for v in coords]
                ys = [v[1] for v in coords]
                hs = [xs[i+1] - xs[i] for i in range(len(xs)-1)]
                ds = [(ys[i+1] - ys[i]) / hs[i] for i in range(len(hs))]
                slopes = [0.0] * len(xs)
                # Shape-preserving PCHIP tangents prevent overshoot near peaks.
                if len(xs) == 2:
                    slopes[0] = slopes[1] = ds[0]
                else:
                    for i in range(1, len(xs)-1):
                        if ds[i-1] * ds[i] <= 0:
                            slopes[i] = 0.0
                        else:
                            w1 = 2*hs[i] + hs[i-1]
                            w2 = hs[i] + 2*hs[i-1]
                            slopes[i] = (w1+w2) / (w1/ds[i-1] + w2/ds[i])
                    denom0 = hs[0] + hs[1]
                    slopes[0] = ((2*hs[0]+hs[1])*ds[0] - hs[0]*ds[1]) / denom0 if denom0 > 1e-9 else 0.0
                    if slopes[0]*ds[0] <= 0:
                        slopes[0] = 0.0
                    elif abs(slopes[0]) > 3*abs(ds[0]):
                        slopes[0] = 3*ds[0]
                    denom1 = hs[-1] + hs[-2]
                    slopes[-1] = ((2*hs[-1]+hs[-2])*ds[-1] - hs[-1]*ds[-2]) / denom1 if denom1 > 1e-9 else 0.0
                    if slopes[-1]*ds[-1] <= 0:
                        slopes[-1] = 0.0
                    elif abs(slopes[-1]) > 3*abs(ds[-1]):
                        slopes[-1] = 3*ds[-1]
                path.moveTo(r.left(), ys[0])
                path.lineTo(xs[0], ys[0])
                for i, h in enumerate(hs):
                    x0, y0 = xs[i], ys[i]
                    x1, y1 = xs[i+1], ys[i+1]
                    path.cubicTo(x0+h/3, y0+slopes[i]*h/3,
                                 x1-h/3, y1-slopes[i+1]*h/3, x1, y1)
                path.lineTo(r.right(), ys[-1])
        p.setPen(QPen(QColor("#42d9f5"), 2.8)); p.drawPath(path)
        for i, pt in enumerate(self.points):
            x = self.hz_to_x(pt["hz"], r); y = self.gain_to_y(pt["gain"], r)
            col = QColor(self.COLORS[i % len(self.COLORS)])
            p.setBrush(col); p.setPen(QPen(QColor("#ffffff"), 2 if i == self.selected else 1))
            rad = 7 if i == self.selected else 5.5
            p.drawEllipse(QRectF(x-rad, y-rad, rad*2, rad*2))
            if i == self.selected:
                p.setPen(QColor("#f1f6ff")); p.drawText(int(x-55), int(y-18), 115, 16, Qt.AlignmentFlag.AlignHCenter, f"{pt['hz']} Hz  {pt['gain']:+.1f} dB")
        p.setPen(QColor("#91a2b8")); p.drawText(62, self.height()-8, "FIVE-BAND EQ    •    DRAG A DOT TO EDIT FREQUENCY AND GAIN")

    def _nearest(self, pos):
        r = self.plot_rect(); best = (None, 1e9)
        for i, pt in enumerate(self.points):
            x = self.hz_to_x(pt["hz"], r); y = self.gain_to_y(pt["gain"], r)
            d = (x-pos.x())**2 + (y-pos.y())**2
            if d < best[1]: best = (i, d)
        return best[0] if best[1] <= 22**2 else None

    def _log_graph_error(self):
        """Log callback failures instead of letting PyQt abort the whole app."""
        try:
            CONFIG.mkdir(parents=True, exist_ok=True)
            with (CONFIG / "graph-errors.log").open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
                log.write("\n--- graph event failed ---\n")
        except Exception:
            traceback.print_exc()

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                idx = self._nearest(event.position())
                if idx is not None:
                    self.selected = idx
                    self.selectionChanged.emit(idx)
                    self.dragging = True
                    self.update()
                # Clicking empty graph space does nothing: there are always
                # exactly five bands, and users edit them by dragging dots.
                event.accept()
                return
            event.accept()
        except Exception:
            self.dragging = False
            self._log_graph_error()
            event.accept()

    def mouseMoveEvent(self, event):
        try:
            if self.dragging and 0 <= self.selected < len(self.points):
                r = self.plot_rect()
                pos = event.position()
                ordered = sorted(self.points, key=lambda point: point["hz"])
                current = self.points[self.selected]
                position = ordered.index(current)
                low = 20 if position == 0 else ordered[position-1]["hz"] + 10
                high = 20000 if position == 4 else ordered[position+1]["hz"] - 10
                hz = max(low, min(high, self.x_to_hz(pos.x(), r)))
                self.points[self.selected] = {
                    "hz": hz,
                    "gain": self.y_to_gain(pos.y(), r),
                }
                self.pointsChanged.emit()
                self.update()
            event.accept()
        except Exception:
            self.dragging = False
            self._log_graph_error()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
        event.accept()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Logitech + ASTRO Command Center")
        self.resize(960, 680)
        self.setMinimumSize(760, 560)
        self._last_hardware_balance = None
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background:{BG}; color:{TEXT}; font-family:'Noto Sans'; font-size:10pt; }}
            QFrame#panel {{ background:{PANEL}; border:1px solid #26394d; border-radius:10px; }}
            QLabel#title {{ color:#f4f7ff; font-size:23px; font-weight:800; letter-spacing:1px; }}
            QLabel#muted {{ color:#879bb2; }}
            QPushButton {{ background:#17283a; border:1px solid #30465c; border-radius:6px; padding:8px 13px; color:{TEXT}; }}
            QPushButton:hover {{ border-color:{CYAN}; background:#1b3448; }}
            QPushButton#primary {{ background:#5b45a8; border:1px solid #9b83ff; font-weight:700; }}
            QPushButton:disabled {{ color:#657386; }}
            QListWidget {{ background:#0b1420; border:1px solid #26394d; border-radius:7px; }}
            QListWidget::item {{ padding:12px; border-bottom:1px solid #1d2b3b; }}
            QSpinBox, QDoubleSpinBox, QComboBox {{ background:#0b1420; border:1px solid #30465c; border-radius:5px; padding:6px; min-width:90px; color:#f1f6ff; }}
            QTabWidget::pane {{ border:1px solid #26394d; background:#0d1723; }}
            QTabBar::tab {{ background:#0b1420; color:#9aabc0; padding:15px 12px; border:0; border-bottom:1px solid #203247; min-width:112px; }}
            QTabBar::tab:selected {{ color:#ffffff; background:#17283a; border-left:3px solid {ACCENT}; font-weight:700; }}
        """)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        title = QLabel("LOGITECH  /  ASTRO DEVICE CENTER")
        title.setObjectName("title")
        subtitle = QLabel("MICE  •  KEYBOARDS  •  HEADSETS  •  NOBARA LINUX")
        subtitle.setObjectName("muted")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading)
        header.addStretch()
        self.scan_btn = QPushButton("Scan for devices")
        self.scan_btn.clicked.connect(self.scan)
        header.addWidget(self.scan_btn)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.West)
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)
        self.tabs.addTab(self.build_devices_tab(), "All devices")
        self.tabs.addTab(self.build_logitech_tab(), "Logitech controls")
        self.tabs.addTab(self.build_eq_tab(), "Parametric EQ")
        self.tabs.addTab(self.build_balance_tab(), "Game/Voice balance")

        footer = QLabel("Unofficial community project • Not affiliated with Logitech or ASTRO")
        footer.setObjectName("muted")
        layout.addWidget(footer)
        self.scan()
        # Watch the active onboard slot so physical headset button presses are
        # reflected in the GUI. Polling is used because eh-fifty exposes the
        # active slot state, not a Qt signal for the physical button.
        self.preset_poll_timer = QTimer(self)
        # Read live A50 rocker position often enough for the GUI to follow it.
        self.preset_poll_timer.setInterval(500)
        self.preset_poll_timer.timeout.connect(self.poll_headset_preset)

    def build_devices_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        top = QFrame(); top.setObjectName("panel")
        top_l = QVBoxLayout(top)
        self.status = QLabel("Looking for connected Logitech and ASTRO devices…")
        self.status.setStyleSheet("font-size:16px;font-weight:600;")
        self.status_detail = QLabel("USB detection is read-only. Supported controls are listed by device.")
        self.status_detail.setObjectName("muted")
        top_l.addWidget(self.status)
        top_l.addWidget(self.status_detail)
        layout.addWidget(top)

        panel = QFrame(); panel.setObjectName("panel")
        pl = QVBoxLayout(panel)
        pl.addWidget(QLabel("CONNECTED USB DEVICES"))
        self.devices = QListWidget()
        pl.addWidget(self.devices)
        layout.addWidget(panel, 1)
        note = QLabel("Mouse controls use libratbag when the mouse is supported. Other Logitech settings are handled through Solaar when available.")
        note.setObjectName("muted")
        layout.addWidget(note)
        return page

    def build_logitech_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        intro = QLabel("LOGITECH DEVICE CONTROLS")
        intro.setStyleSheet("font-size:18px;font-weight:700;color:#21d4fd;")
        layout.addWidget(intro)
        explainer = QLabel(
            "Supported gaming mice expose DPI and button remapping through libratbag. "
            "Logitech keyboards and other HID++ devices can be opened in Solaar, which "
            "shows the settings supported by each exact model."
        )
        explainer.setWordWrap(True)
        explainer.setObjectName("muted")
        layout.addWidget(explainer)

        mouse_panel = QFrame(); mouse_panel.setObjectName("panel")
        mouse_box = QVBoxLayout(mouse_panel)
        row = QHBoxLayout()
        row.addWidget(QLabel("SUPPORTED MOUSE"))
        self.logitech_mouse_combo = QComboBox()
        self.logitech_mouse_combo.currentIndexChanged.connect(self.load_logitech_mouse)
        row.addWidget(self.logitech_mouse_combo, 1)
        refresh = QPushButton("Refresh mice")
        refresh.clicked.connect(self.scan_logitech_mice)
        row.addWidget(refresh)
        mouse_box.addLayout(row)

        dpi_row = QHBoxLayout()
        dpi_row.addWidget(QLabel("DPI"))
        self.logitech_dpi_combo = QComboBox()
        dpi_row.addWidget(self.logitech_dpi_combo)
        apply_dpi = QPushButton("Apply DPI")
        apply_dpi.setObjectName("primary")
        apply_dpi.clicked.connect(self.apply_logitech_dpi)
        dpi_row.addWidget(apply_dpi)
        self.logitech_mouse_status = QLabel("Select a supported mouse.")
        self.logitech_mouse_status.setObjectName("muted")
        dpi_row.addWidget(self.logitech_mouse_status, 1)
        mouse_box.addLayout(dpi_row)

        mouse_box.addWidget(QLabel("BUTTON MAPPING"))
        self.logitech_button_rows = QVBoxLayout()
        mouse_box.addLayout(self.logitech_button_rows)
        apply_buttons = QPushButton("Apply button mappings")
        apply_buttons.clicked.connect(self.apply_logitech_buttons)
        mouse_box.addWidget(apply_buttons, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(mouse_panel, 1)

        other_panel = QFrame(); other_panel.setObjectName("panel")
        other_box = QHBoxLayout(other_panel)
        other_text = QLabel(
            "Keyboard keys, receiver settings, and model specific options are exposed by Solaar. "
            "A50 controls stay in the EQ and Game/Chat tabs."
        )
        other_text.setWordWrap(True)
        other_box.addWidget(other_text, 1)
        self.solaar_btn = QPushButton("Open Solaar device settings")
        self.solaar_btn.clicked.connect(self.open_solaar)
        other_box.addWidget(self.solaar_btn)
        layout.addWidget(other_panel)
        self.scan_logitech_mice()
        return page

    def current_logitech_mouse(self):
        return self.logitech_mouse_combo.currentData()

    def clear_logitech_button_rows(self):
        while self.logitech_button_rows.count():
            item = self.logitech_button_rows.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def scan_logitech_mice(self):
        current = self.current_logitech_mouse() if hasattr(self, "logitech_mouse_combo") else None
        scan_error = None
        self.logitech_mouse_combo.blockSignals(True)
        self.logitech_mouse_combo.clear()
        try:
            mice = logitech_backend.list_mice()
            for mouse in mice:
                self.logitech_mouse_combo.addItem(mouse["name"], mouse["device"])
            if current:
                index = self.logitech_mouse_combo.findData(current)
                if index >= 0:
                    self.logitech_mouse_combo.setCurrentIndex(index)
        except Exception as exc:
            scan_error = str(exc)
        self.logitech_mouse_combo.blockSignals(False)
        self.solaar_btn.setEnabled(bool(logitech_backend.solaar_path()))
        if not self.logitech_mouse_combo.count():
            self.logitech_mouse_status.setText(scan_error or
                "No libratbag mouse found. On Nobara/Fedora install libratbag-ratbagd, then refresh; "
                "unsupported mice will not appear here.")
            self.clear_logitech_button_rows()
        else:
            self.load_logitech_mouse()

    def load_logitech_mouse(self, *_):
        device = self.current_logitech_mouse()
        self.clear_logitech_button_rows()
        self.logitech_dpi_combo.clear()
        if not device:
            return
        try:
            values = logitech_backend.dpi_values(device)
            for value in values:
                self.logitech_dpi_combo.addItem(str(value), value)
            current = logitech_backend.current_dpi(device)
            index = self.logitech_dpi_combo.findData(current)
            if index < 0:
                self.logitech_dpi_combo.addItem(str(current), current)
                index = self.logitech_dpi_combo.count() - 1
            self.logitech_dpi_combo.setCurrentIndex(index)

            count = logitech_backend.button_count(device)
            for button in range(count):
                row = QHBoxLayout()
                row.addWidget(QLabel(f"Button {button + 1}"))
                current_action = logitech_backend.button_action(device, button)
                choice = QComboBox()
                choice.addItem(f"Keep current — {current_action}", -1)
                for target in range(count):
                    choice.addItem(f"Mouse button {target + 1}", target)
                match = re.search(r"(?:button|Button)\s+(\d+)", current_action)
                if match:
                    target_index = choice.findData(int(match.group(1)) - 1)
                    if target_index >= 0:
                        choice.setCurrentIndex(target_index)
                row.addWidget(choice, 1)
                container = QWidget()
                container.setLayout(row)
                self.logitech_button_rows.addWidget(container)
                container.source_button = button
                container.button_choice = choice
            self.logitech_mouse_status.setText(f"Connected through ratbagd • Current DPI: {current}")
        except Exception as exc:
            self.logitech_mouse_status.setText(str(exc))

    def apply_logitech_dpi(self):
        device = self.current_logitech_mouse()
        value = self.logitech_dpi_combo.currentData()
        if not device or value is None:
            return
        try:
            actual = logitech_backend.set_dpi(device, value)
            self.logitech_mouse_status.setText(f"DPI applied and read back: {actual}")
        except Exception as exc:
            self.logitech_mouse_status.setText(f"Could not apply DPI: {exc}")

    def apply_logitech_buttons(self):
        device = self.current_logitech_mouse()
        if not device:
            return
        try:
            changed = 0
            for index in range(self.logitech_button_rows.count()):
                container = self.logitech_button_rows.itemAt(index).widget()
                source = container.source_button
                choice = container.button_choice
                target = choice.currentData()
                if target is not None and target >= 0 and target != source:
                    logitech_backend.map_button_to_button(device, source, target)
                    changed += 1
            self.logitech_mouse_status.setText(
                f"Applied {changed} button mapping(s). Restart the scan to read back every mapping."
            )
        except Exception as exc:
            self.logitech_mouse_status.setText(f"Could not apply button mapping: {exc}")

    def open_solaar(self):
        binary = logitech_backend.solaar_path()
        if not binary:
            self.logitech_mouse_status.setText(
                "Solaar is not installed. Install it from your Nobara/Fedora software source to manage supported keyboards and receivers."
            )
            return
        from PyQt6.QtCore import QProcess
        if not QProcess.startDetached(binary, ["--window=show"]):
            self.logitech_mouse_status.setText("Could not start Solaar.")

    def build_eq_tab(self):
        page = QWidget(); layout = QVBoxLayout(page)
        intro = QLabel("PARAMETRIC EQ  /  CUSTOM CURVE")
        intro.setStyleSheet("font-size:18px;font-weight:700;color:#21d4fd;")
        layout.addWidget(intro)
        explainer = QLabel("Click the graph to add a band • drag a dot to change frequency and gain • right-click a dot to remove it")
        explainer.setWordWrap(True); explainer.setObjectName("muted"); layout.addWidget(explainer)

        device_row = QHBoxLayout(); device_row.addWidget(QLabel("ONBOARD HEADSET PRESET"))
        self.slot_combo = QComboBox(); self.slot_combo.addItems(["Preset 1", "Preset 2", "Preset 3"])
        self.slot_combo.currentIndexChanged.connect(self.change_onboard_slot); device_row.addWidget(self.slot_combo)
        self.connect_headset_btn = QPushButton("Connect / read headset"); self.connect_headset_btn.clicked.connect(self.connect_headset); device_row.addWidget(self.connect_headset_btn)
        self.device_status = QLabel("Headset not connected"); self.device_status.setObjectName("muted"); device_row.addWidget(self.device_status, 1)
        layout.addLayout(device_row)

        self.headset_connected = False; self.surround_available = False; self.active_onboard_slot = 1
        surround_panel = QFrame(); surround_panel.setObjectName("panel"); surround_row = QHBoxLayout(surround_panel)
        surround_title = QLabel("DOLBY / SURROUND SOUND"); surround_title.setStyleSheet("font-weight:700;color:#edf4ff;"); surround_row.addWidget(surround_title)
        self.surround_toggle = QPushButton("HOW TO ENABLE DOLBY"); self.surround_toggle.setObjectName("primary"); self.surround_toggle.clicked.connect(self.show_dolby_help); surround_row.addWidget(self.surround_toggle)
        self.surround_status = QLabel("Use the physical Dolby button. No verified Gen 4 USB software toggle is available.")
        self.surround_status.setObjectName("muted"); self.surround_status.setWordWrap(True); surround_row.addWidget(self.surround_status, 1)
        layout.addWidget(surround_panel)

        graph_panel = QFrame(); graph_panel.setObjectName("panel"); graph_layout = QVBoxLayout(graph_panel)
        graph_layout.setContentsMargins(10, 10, 10, 8)
        self.eq_graph = EQCurveWidget(load_eq()); self.eq_graph.pointsChanged.connect(self.sync_point_fields)
        self.eq_graph.selectionChanged.connect(self.load_selected_fields); graph_layout.addWidget(self.eq_graph)
        layout.addWidget(graph_panel, 1)

        editor = QFrame(); editor.setObjectName("panel"); row = QHBoxLayout(editor)
        row.addWidget(QLabel("BAND 1–5 • SELECT A DOT"))
        self.point_hz = QSpinBox(); self.point_hz.setRange(20,20000); self.point_hz.setSuffix(" Hz"); self.point_hz.setValue(1000); row.addWidget(self.point_hz)
        self.point_gain = QDoubleSpinBox(); self.point_gain.setRange(-20,20); self.point_gain.setDecimals(1); self.point_gain.setSingleStep(.5); self.point_gain.setSuffix(" dB"); row.addWidget(self.point_gain)
        self.point_hz.valueChanged.connect(lambda v: self.eq_graph.set_selected_value("hz",v))
        self.point_gain.valueChanged.connect(lambda v: self.eq_graph.set_selected_value("gain",v))
        layout.addWidget(editor)

        buttons = QHBoxLayout()
        self.save_headset_btn = QPushButton("SAVE FIVE BANDS TO HEADSET"); self.save_headset_btn.setObjectName("primary"); self.save_headset_btn.setEnabled(False); self.save_headset_btn.clicked.connect(self.save_to_headset); buttons.addWidget(self.save_headset_btn)
        save = QPushButton("SAVE LOCAL PROFILE"); save.clicked.connect(self.save_eq); buttons.addWidget(save)
        reset = QPushButton("RESET CURVE"); reset.clicked.connect(self.reset_eq); buttons.addWidget(reset); buttons.addStretch(); layout.addLayout(buttons)
        warning = QLabel("This graph has exactly five EQ bands. Drag each dot to adjust its frequency and gain. Local profiles save all five bands; the A50 Gen 4 headset stores five gain values. Frequency positions are not currently programmable through the verified headset interface.")
        warning.setWordWrap(True); warning.setStyleSheet("color:#ffcf70;font-weight:600;"); layout.addWidget(warning)
        self.load_selected_fields(self.eq_graph.selected)
        return page

    def _set_headset_state(self, connected, message):
        self.headset_connected = connected
        self.device_status.setText(message)
        self.save_headset_btn.setEnabled(connected)

    def _set_gain_controls(self, gains):
        # The A50 Gen 4 has exactly five hardware gain bands.
        ordered = sorted(self.eq_graph.points, key=lambda point: point["hz"])
        if len(ordered) != 5:
            ordered = [dict(point) for point in DEFAULTS]
        for point, gain in zip(ordered, gains[:5]):
            point["gain"] = max(-20.0, min(20.0, float(gain)))
        self.eq_graph.points = ordered
        self.eq_graph.selected = max(0, min(4, self.eq_graph.selected))
        self.eq_graph.update()
        self.load_selected_fields(self.eq_graph.selected)

    def sync_point_fields(self):
        self.load_selected_fields(self.eq_graph.selected)

    def load_selected_fields(self, index):
        if not hasattr(self, "point_hz") or index < 0 or index >= len(self.eq_graph.points): return
        pt = self.eq_graph.points[index]
        self.point_hz.blockSignals(True); self.point_gain.blockSignals(True)
        self.point_hz.setValue(int(pt["hz"])); self.point_gain.setValue(float(pt["gain"]))
        self.point_hz.blockSignals(False); self.point_gain.blockSignals(False)

    def connect_headset(self):
        try:
            slot, gains, balance = astro_backend.read_headset_state()
            self.active_onboard_slot = slot
            self.slot_combo.blockSignals(True)
            self.slot_combo.setCurrentIndex(slot - 1)
            self.slot_combo.blockSignals(False)
            self._set_gain_controls(gains)
            self.apply_hardware_balance(balance)
            self._set_headset_state(True, f"Connected • A50 Gen 4 • Preset {slot} • Game/Chat sync active")
            self._refresh_surround_capability()
            self.preset_poll_timer.start()
        except Exception as exc:
            self.preset_poll_timer.stop()
            self._set_headset_state(False, "Could not connect / read headset")
            self.surround_available = False
            self.surround_status.setText(
                "Headset not connected. Dolby processing, when supported by the audio input, "
                "is switched with the physical Dolby button on the headset."
            )
            QMessageBox.warning(
                self, "Headset connection failed",
                f"Could not read an A50 Gen 4 onboard EQ preset.\n\n{exc}\n\n"
                "Check that the base station is connected by USB and that your user has USB access."
            )

    def poll_headset_preset(self):
        """Mirror physical EQ-button preset changes into the GUI."""
        if not self.headset_connected:
            return
        try:
            slot, gains, balance = astro_backend.read_headset_state()
        except Exception as exc:
            # Do not interrupt the user with a dialog for a transient poll
            # failure; the next poll may succeed if USB briefly resets.
            self.device_status.setText(f"Headset sync paused • {exc}")
            return
        self.apply_hardware_balance(balance)
        if slot != self.active_onboard_slot:
            self.active_onboard_slot = slot
            self.slot_combo.blockSignals(True)
            self.slot_combo.setCurrentIndex(slot - 1)
            self.slot_combo.blockSignals(False)
            self._set_gain_controls(gains)
            self.device_status.setText(
                f"Connected • A50 Gen 4 • Preset {slot} selected on headset"
            )
    def _refresh_surround_capability(self):
        """Explain the physical Dolby control without claiming unsupported USB control."""
        self.surround_available = False
        self.surround_status.setText(
            "A50 Gen 4 detected. Dolby Audio is controlled by the physical Dolby button. "
            "The documented USB HID command set has no verified Dolby read/write command, "
            "so this app will not send guessed commands or display a fake ON/OFF state."
        )

    def show_dolby_help(self):
        QMessageBox.information(
            self,
            "A50 Gen 4 Dolby Audio",
            "The A50 Gen 4's Dolby processing is switched using the physical Dolby button "
            "on the headset.\n\n"
            "For the base station's Dolby Digital headphone processing, connect a compatible "
            "optical (TOSLINK) source to OPTICAL IN and configure that source for Dolby "
            "Digital / Bitstream output. A PCM-only or USB-only signal is not a guarantee "
            "that the base station's optical Dolby processor is being used.\n\n"
            "The known Gen 4 USB HID protocol does not provide a verified software command "
            "to read or change the Dolby state. The app therefore leaves this as a physical "
            "headset control rather than pretending a software switch works."
        )

    def change_onboard_slot(self, index):
        if not self.headset_connected or index < 0:
            return
        slot = index + 1
        try:
            gains = astro_backend.activate_slot(slot)
            self.active_onboard_slot = slot
            self._set_gain_controls(gains)
            self.device_status.setText(f"Connected • A50 Gen 4 • Preset {slot} active")
        except Exception as exc:
            self.slot_combo.blockSignals(True)
            self.slot_combo.setCurrentIndex(self.active_onboard_slot - 1)
            self.slot_combo.blockSignals(False)
            QMessageBox.warning(self, "Preset switch failed", str(exc))

    def save_to_headset(self):
        gains = [int(round(x["gain"])) for x in sorted(self.eq_graph.points, key=lambda x: x["hz"])]
        try:
            astro_backend.write_slot(self.active_onboard_slot, gains)
            self.device_status.setText(
                f"Saved to A50 Gen 4 • Onboard Preset {self.active_onboard_slot}"
            )
            QMessageBox.information(
                self, "Headset preset saved",
                f"Preset {self.active_onboard_slot} was written to the A50 Gen 4 base station."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Headset save failed", str(exc))

    def load_balance(self):
        """Load the user's saved GUI balance preference (-100 Game to +100 Chat)."""
        try:
            data = json.loads(BALANCE_FILE.read_text(encoding="utf-8"))
            return max(-100, min(100, int(data.get("balance", 0))))
        except Exception:
            return 0

    def build_balance_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        intro = QLabel("GAME / CHAT BALANCE")
        intro.setStyleSheet("font-size:18px;font-weight:700;color:#21d4fd;")
        layout.addWidget(intro)
        explainer = QLabel(
            "Slide toward Game to favor game audio, or toward Voice / Chat to favor chat. "
            "The physical A50 balance button is also monitored and its changes are mirrored here."
        )
        explainer.setWordWrap(True)
        explainer.setObjectName("muted")
        layout.addWidget(explainer)

        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        self.balance_readout = QLabel()
        self.balance_readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.balance_readout.setStyleSheet("font-size:20px;font-weight:700;color:#21d4fd;")
        box.addWidget(self.balance_readout)
        labels = QHBoxLayout()
        labels.addWidget(QLabel("GAME"))
        labels.addStretch()
        labels.addWidget(QLabel("VOICE / CHAT"))
        box.addLayout(labels)
        self.balance_slider = QSlider(Qt.Orientation.Horizontal)
        self.balance_slider.setRange(-100, 100)
        self.balance_slider.setSingleStep(1)
        self.balance_slider.setPageStep(5)
        self.balance_slider.setValue(self.load_balance())
        self.balance_slider.setEnabled(True)
        self.balance_slider.setToolTip("Move left for Game, right for Voice / Chat")
        self.balance_slider.valueChanged.connect(self.on_balance_slider_changed)
        box.addWidget(self.balance_slider)

        center = QPushButton("CENTER BALANCE")
        center.clicked.connect(self.center_balance)
        box.addWidget(center, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(panel)

        actions = QHBoxLayout()
        save = QPushButton("SAVE BALANCE PROFILE")
        save.clicked.connect(self.save_balance)
        actions.addWidget(save)
        actions.addStretch()
        layout.addLayout(actions)

        self.balance_status = QLabel(
            "Move the slider to adjust the A50 Game / Chat mix. Changes are sent to the "
            "headset and checked against its live balance reading."
        )
        self.balance_status.setWordWrap(True)
        self.balance_status.setStyleSheet("color:#ffcf70;font-weight:600;")
        layout.addWidget(self.balance_status)
        layout.addStretch()
        self.update_balance_readout(self.balance_slider.value())
        return page

    @staticmethod
    def slider_to_hardware_balance(value):
        # Protocol: 0 = all Game, 255 = all Chat.
        return max(0, min(255, int(round((int(value) + 100) * 255.0 / 200.0))))

    @staticmethod
    def hardware_to_slider_balance(raw):
        return max(-100, min(100, int(round((int(raw) * 200.0 / 255.0) - 100))))

    def on_balance_slider_changed(self, value):
        self.update_balance_readout(value)
        if not self.headset_connected:
            if hasattr(self, "balance_status"):
                self.balance_status.setText(
                    "Slider changed locally. Connect the A50 to apply this balance to the headset."
                )
            return
        try:
            target = self.slider_to_hardware_balance(value)
            actual = astro_backend.write_balance(target)
            self._last_hardware_balance = actual
            if hasattr(self, "balance_status"):
                self.balance_status.setText(
                    f"Headset balance updated and verified • Hardware {actual}/255."
                )
        except Exception as exc:
            if hasattr(self, "balance_status"):
                self.balance_status.setText(f"Could not apply balance to headset: {exc}")

    def center_balance(self):
        # Force a write even if the GUI slider already happens to show zero.
        self.balance_slider.blockSignals(True)
        self.balance_slider.setValue(0)
        self.balance_slider.blockSignals(False)
        self.update_balance_readout(0)
        if not self.headset_connected:
            self.balance_status.setText(
                "GUI centered, but the A50 is not connected. Connect the headset to apply 50/50."
            )
            return
        try:
            actual = astro_backend.write_balance(128)
            self._last_hardware_balance = actual
            # Reflect the exact value read back from the headset.
            slider_value = self.hardware_to_slider_balance(actual)
            self.balance_slider.blockSignals(True)
            self.balance_slider.setValue(slider_value)
            self.balance_slider.blockSignals(False)
            self.update_balance_readout(slider_value)
            self.balance_status.setText(
                f"CENTER BALANCE applied • Game/Chat hardware value {actual}/255 • "
                "live headset read-back verified."
            )
        except Exception as exc:
            self.balance_status.setText(f"CENTER BALANCE failed: {exc}")

    def apply_hardware_balance(self, raw_balance):
        """Mirror a changed physical rocker position without fighting GUI dragging."""
        raw = max(0, min(255, int(raw_balance)))
        # Avoid overwriting a user's GUI adjustment on every poll. Only move the
        # slider on initial connection or when the physical headset value changes.
        if self._last_hardware_balance == raw:
            return
        self._last_hardware_balance = raw
        slider_value = self.hardware_to_slider_balance(raw)
        self.balance_slider.blockSignals(True)
        self.balance_slider.setValue(slider_value)
        self.balance_slider.blockSignals(False)
        self.update_balance_readout(slider_value)
        if hasattr(self, "balance_status"):
            self.balance_status.setText(
                f"Physical A50 balance changed • Hardware value {raw}/255 • "
                "The slider has been synchronized with the headset button."
            )

    def update_balance_readout(self, value):
        # -100 = all Game, 0 = even, +100 = all Chat.
        game_percent = int(round(50 - (value / 2.0)))
        chat_percent = 100 - game_percent
        if value == 0:
            text = "GAME 50  |  CHAT 50 — CENTERED"
        else:
            text = f"GAME {game_percent}  |  CHAT {chat_percent}"
        self.balance_readout.setText(text)

    def save_balance(self):
        CONFIG.mkdir(parents=True, exist_ok=True)
        value = self.balance_slider.value()
        BALANCE_FILE.write_text(json.dumps({"balance": value}, indent=2), encoding="utf-8")
        QMessageBox.information(
            self, "Balance profile saved",
            f"Your Game / Chat balance preference was saved locally:\n{BALANCE_FILE}"
        )

    def save_eq(self):
        CONFIG.mkdir(parents=True, exist_ok=True)
        points = sorted(self.eq_graph.points, key=lambda point: point["hz"])[:5]
        if len(points) != 5:
            points = [dict(point) for point in DEFAULTS]
        EQ_FILE.write_text(json.dumps(points, indent=2), encoding="utf-8")
        QMessageBox.information(self, "EQ profile saved", f"Your parametric EQ curve was saved locally:\n{EQ_FILE}")

    def reset_eq(self):
        self.eq_graph.points = [dict(x) for x in DEFAULTS]
        self.eq_graph.selected = 0
        self.eq_graph.pointsChanged.emit(); self.eq_graph.selectionChanged.emit(0); self.eq_graph.update()

    def scan(self):
        self.devices.clear()
        try:
            found = discover()
        except Exception as exc:
            self.status.setText("Device scan could not complete")
            self.status_detail.setText(str(exc))
            return
        try:
            ratbag_mice = logitech_backend.list_mice()
        except Exception:
            ratbag_mice = []
        if hasattr(self, "logitech_mouse_combo"):
            self.scan_logitech_mice()
        if not found and not ratbag_mice:
            self.status.setText("No Logitech or ASTRO USB device detected")
            self.status_detail.setText("Connect a device by USB or receiver, then scan again.")
            self.devices.addItem("No Logitech or ASTRO USB devices found.")
            return
        self.status.setText(f"Found {len(found) + len(ratbag_mice)} Logitech / ASTRO device record(s)")
        self.status_detail.setText("Known A50 models use USB IDs; mouse control support comes from ratbagd.")
        for d in found:
            item = QListWidgetItem(f"{d.name}\nUSB {d.usb_id}  •  {d.detail}")
            item.setToolTip(f"Manufacturer: {d.manufacturer}\nProduct: {d.product}")
            self.devices.addItem(item)
        for mouse in ratbag_mice:
            self.devices.addItem(f"{mouse['name']}\nMouse controls available • libratbag")

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("A50 Command Center")
    app.setWindowIcon(QIcon("assets/a50-command-center.svg"))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
