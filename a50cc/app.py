import sys, json, traceback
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
                            "gain": max(-7.0, min(7.0, float(item.get("gain", 0)))),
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


class EQSliderPanel(QWidget):
    """Five vertical gain sliders with editable band frequencies."""
    pointsChanged = pyqtSignal()
    selectionChanged = pyqtSignal(int)

    def __init__(self, points):
        super().__init__()
        self.points = [dict(point) for point in points]
        self.selected = 0 if self.points else -1
        self.sliders = []
        self.frequency_labels = []
        self.value_labels = []
        self.setMinimumHeight(300)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 12, 24, 12)
        layout.setSpacing(18)
        for index, point in enumerate(self.points):
            band = QWidget(self)
            column = QVBoxLayout(band)
            column.setContentsMargins(8, 4, 8, 4)
            column.setSpacing(6)

            title = QLabel(f"BAND {index + 1}")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setStyleSheet("font-weight:700;color:#edf4ff;")
            frequency = QLabel(self._format_hz(point["hz"]))
            frequency.setAlignment(Qt.AlignmentFlag.AlignCenter)
            frequency.setObjectName("muted")
            value = QLabel(f"{float(point['gain']):+.1f} dB")
            value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            value.setStyleSheet("font-weight:700;color:#42d9f5;")

            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(-7, 7)
            slider.setSingleStep(1)
            slider.setPageStep(3)
            slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
            slider.setTickInterval(5)
            slider.setMinimumHeight(190)
            slider.setValue(int(round(float(point["gain"]))))
            slider.valueChanged.connect(
                lambda gain, band_index=index: self._gain_changed(band_index, gain)
            )
            slider.sliderPressed.connect(
                lambda band_index=index: self._select_band(band_index)
            )

            column.addWidget(title)
            column.addWidget(frequency)
            column.addWidget(value)
            column.addWidget(slider, 1, Qt.AlignmentFlag.AlignHCenter)
            layout.addWidget(band, 1)
            self.sliders.append(slider)
            self.frequency_labels.append(frequency)
            self.value_labels.append(value)

    @staticmethod
    def _format_hz(hz):
        hz = int(hz)
        return f"{hz / 1000:g} kHz" if hz >= 1000 else f"{hz} Hz"

    def _select_band(self, index):
        if self.selected != index:
            self.selected = index
            self.selectionChanged.emit(index)

    def _gain_changed(self, index, gain):
        self._select_band(index)
        self.points[index]["gain"] = float(gain)
        self.value_labels[index].setText(f"{gain:+d} dB")
        self.pointsChanged.emit()

    def refresh(self):
        for index, point in enumerate(self.points):
            self.frequency_labels[index].setText(self._format_hz(point["hz"]))
            self.value_labels[index].setText(f"{float(point['gain']):+.1f} dB")
            slider = self.sliders[index]
            slider.blockSignals(True)
            slider.setValue(int(round(float(point["gain"]))))
            slider.blockSignals(False)

    def set_selected_value(self, key, value):
        if self.selected < 0 or self.selected >= len(self.points):
            return
        if key == "hz":
            ordered = sorted(self.points, key=lambda point: point["hz"])
            current = self.points[self.selected]
            position = ordered.index(current)
            low = 20 if position == 0 else ordered[position - 1]["hz"] + 10
            high = 20000 if position == len(ordered) - 1 else ordered[position + 1]["hz"] - 10
            value = max(low, min(high, int(value)))
        else:
            value = max(-7.0, min(7.0, float(value)))
        self.points[self.selected][key] = value
        self.refresh()
        self.pointsChanged.emit()


class DpiStageLine(QWidget):
    stageSelected = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = []
        self.selected = 0
        self.setMinimumHeight(78)

    def set_stages(self, values, active=0):
        self.values = list(values)
        self.selected = max(0, min(active, len(self.values) - 1)) if self.values else 0
        self.update()

    def _x(self, value):
        import math
        left, right = 34, max(35, self.width() - 35)
        low = min(self.values or [400]); high = max(self.values or [4000])
        low = max(100, low); high = max(low + 1, high)
        t = (math.log(max(low, value)) - math.log(low)) / (math.log(high) - math.log(low))
        return left + t * (right - left)

    def paintEvent(self, event):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = 34; left, right = 34, max(35, self.width() - 35)
        p.setPen(QPen(QColor("#687789"), 2)); p.drawLine(left, y, right, y)
        if not self.values:
            p.setPen(QColor("#879bb2")); p.drawText(10, 62, "No configurable DPI stages reported")
            return
        for i, value in enumerate(self.values):
            x = self._x(value)
            p.setBrush(QColor("#ffc400" if i == self.selected else "#d6dce5"))
            p.setPen(QPen(QColor("#ffffff"), 1))
            p.drawEllipse(int(x-6), y-6, 12, 12)
            p.setPen(QColor("#ffc400" if i == self.selected else "#a7aec7"))
            p.drawText(int(x-34), 15, 68, 16, Qt.AlignmentFlag.AlignHCenter, str(value))

    def mousePressEvent(self, event):
        if not self.values:
            return
        nearest = min(range(len(self.values)), key=lambda i: abs(self._x(self.values[i]) - event.position().x()))
        self.selected = nearest
        self.stageSelected.emit(nearest)
        self.update()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ASTRO A50 Audio Center")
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
        title = QLabel("ASTRO A50 AUDIO CENTER")
        title.setObjectName("title")
        subtitle = QLabel("HEADSET EQ  •  GAME / CHAT MIX  •  NOBARA LINUX")
        subtitle.setObjectName("muted")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading)
        header.addStretch()
        self.scan_btn = QPushButton("Scan for headsets")
        self.scan_btn.clicked.connect(self.scan)
        header.addWidget(self.scan_btn)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.West)
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)
        self.tabs.addTab(self.build_devices_tab(), "Headset")
        self.tabs.addTab(self.build_eq_tab(), "Parametric EQ")
        self.tabs.addTab(self.build_balance_tab(), "Game/Voice balance")

        footer = QLabel("Unofficial community project • Not affiliated with ASTRO")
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
        # Connect to the A50 automatically after the window is ready. If the
        # base station is still starting up, retry quietly until it appears.
        self.auto_connect_timer = QTimer(self)
        self.auto_connect_timer.setInterval(5000)
        self.auto_connect_timer.timeout.connect(self._auto_connect_headset)
        QTimer.singleShot(500, self._auto_connect_headset)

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

    def build_eq_tab(self):
        page = QWidget(); layout = QVBoxLayout(page)
        intro = QLabel("PARAMETRIC EQ  /  CUSTOM CURVE")
        intro.setStyleSheet("font-size:18px;font-weight:700;color:#21d4fd;")
        layout.addWidget(intro)
        explainer = QLabel("Use the five vertical sliders to adjust band gain. Select a band, then use the logarithmic frequency slider or number box below to set its frequency.")
        explainer.setWordWrap(True); explainer.setObjectName("muted"); layout.addWidget(explainer)

        device_row = QHBoxLayout(); device_row.addWidget(QLabel("ONBOARD HEADSET PRESET"))
        self.slot_combo = QComboBox(); self.slot_combo.addItems(["Preset 1", "Preset 2", "Preset 3"])
        self.slot_combo.currentIndexChanged.connect(self.change_onboard_slot); device_row.addWidget(self.slot_combo)
        self.connect_headset_btn = QPushButton("Connect / read headset"); self.connect_headset_btn.clicked.connect(lambda: self.connect_headset(show_error=True)); device_row.addWidget(self.connect_headset_btn)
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
        self.eq_graph = EQSliderPanel(load_eq()); self.eq_graph.pointsChanged.connect(self.sync_point_fields)
        self.eq_save_timer = QTimer(self)
        self.eq_save_timer.setSingleShot(True)
        self.eq_save_timer.setInterval(400)
        self.eq_save_timer.timeout.connect(self._write_eq_profile)
        self.eq_graph.pointsChanged.connect(self.queue_eq_save)
        self.eq_graph.selectionChanged.connect(self.load_selected_fields); graph_layout.addWidget(self.eq_graph)
        layout.addWidget(graph_panel, 1)

        editor = QFrame(); editor.setObjectName("panel"); row = QHBoxLayout(editor)
        row.addWidget(QLabel("SELECTED BAND • FINE TUNE"))
        row.addWidget(QLabel("FREQUENCY"))
        self.frequency_slider = QSlider(Qt.Orientation.Horizontal)
        self.frequency_slider.setRange(0, 1000)
        self.frequency_slider.setToolTip("Adjust frequency on a logarithmic scale from 20 Hz to 20 kHz")
        self.frequency_slider.setMinimumWidth(180)
        row.addWidget(self.frequency_slider, 1)
        self.point_hz = QSpinBox(); self.point_hz.setRange(20,20000); self.point_hz.setSuffix(" Hz"); self.point_hz.setValue(1000); row.addWidget(self.point_hz)
        self.point_gain = QDoubleSpinBox(); self.point_gain.setRange(-7,7); self.point_gain.setDecimals(1); self.point_gain.setSingleStep(.5); self.point_gain.setSuffix(" dB"); row.addWidget(self.point_gain)
        self.frequency_slider.valueChanged.connect(self.set_selected_frequency_from_slider)
        self.point_hz.valueChanged.connect(lambda v: self.eq_graph.set_selected_value("hz",v))
        self.point_gain.valueChanged.connect(lambda v: self.eq_graph.set_selected_value("gain",v))
        layout.addWidget(editor)

        buttons = QHBoxLayout()
        self.save_headset_btn = QPushButton("SAVE FIVE BANDS TO HEADSET"); self.save_headset_btn.setObjectName("primary"); self.save_headset_btn.setEnabled(False); self.save_headset_btn.clicked.connect(self.save_to_headset); buttons.addWidget(self.save_headset_btn)
        save = QPushButton("SAVE LOCAL PROFILE"); save.setToolTip("EQ changes save automatically; click to save immediately."); save.clicked.connect(self.save_eq); buttons.addWidget(save)
        reset = QPushButton("RESET CURVE"); reset.clicked.connect(self.reset_eq); buttons.addWidget(reset); buttons.addStretch(); layout.addLayout(buttons)
        warning = QLabel("Use the five sliders to adjust each EQ band from −7 to +7 dB. Local profiles save the band frequencies and gains; the A50 Gen 4 stores five gain values. Frequency positions are not programmable through the verified headset interface.")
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
            point["gain"] = max(-7.0, min(7.0, float(gain)))
        self.eq_graph.points = ordered
        self.eq_graph.selected = max(0, min(4, self.eq_graph.selected))
        self.eq_graph.refresh()
        self.load_selected_fields(self.eq_graph.selected)

    @staticmethod
    def frequency_to_slider(hz):
        import math
        safe_hz = max(20, min(20000, int(hz)))
        return int(round(math.log(safe_hz / 20) / math.log(1000) * 1000))

    @staticmethod
    def slider_to_frequency(position):
        return int(round(20 * (1000 ** (int(position) / 1000))))

    def set_selected_frequency_from_slider(self, position):
        self.point_hz.setValue(self.slider_to_frequency(position))

    def sync_point_fields(self):
        self.load_selected_fields(self.eq_graph.selected)

    def load_selected_fields(self, index):
        if not hasattr(self, "point_hz") or index < 0 or index >= len(self.eq_graph.points): return
        pt = self.eq_graph.points[index]
        self.point_hz.blockSignals(True); self.point_gain.blockSignals(True)
        self.frequency_slider.blockSignals(True)
        self.point_hz.setValue(int(pt["hz"])); self.point_gain.setValue(float(pt["gain"]))
        self.frequency_slider.setValue(self.frequency_to_slider(pt["hz"]))
        self.point_hz.blockSignals(False); self.point_gain.blockSignals(False)
        self.frequency_slider.blockSignals(False)

    def _auto_connect_headset(self):
        if self.headset_connected:
            self.auto_connect_timer.stop()
            return
        self.connect_headset(show_error=False)

    def connect_headset(self, show_error=True):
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
            self.auto_connect_timer.stop()
            return True
        except Exception as exc:
            self.preset_poll_timer.stop()
            if show_error:
                self._set_headset_state(False, "Could not connect / read headset")
            else:
                self._set_headset_state(False, f"A50 not connected • retrying in 5 seconds ({exc})")
            self.surround_available = False
            self.surround_status.setText(
                "Headset not connected. Dolby processing, when supported by the audio input, "
                "is switched with the physical Dolby button on the headset."
            )
            self.auto_connect_timer.start()
            if show_error:
                QMessageBox.warning(
                    self, "Headset connection failed",
                    f"Could not read an A50 Gen 4 onboard EQ preset.\n\n{exc}\n\n"
                    "Check that the base station is connected by USB and that your user has USB access."
                )
            return False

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

    def queue_eq_save(self):
        """Debounce local writes while the user is dragging EQ points."""
        self.eq_save_timer.start()

    def _write_eq_profile(self):
        CONFIG.mkdir(parents=True, exist_ok=True)
        points = sorted(self.eq_graph.points, key=lambda point: point["hz"])[:5]
        if len(points) != 5:
            points = [dict(point) for point in DEFAULTS]
        EQ_FILE.write_text(json.dumps(points, indent=2), encoding="utf-8")

    def save_eq(self):
        self.eq_save_timer.stop()
        self._write_eq_profile()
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
            self.status.setText("Headset scan could not complete")
            self.status_detail.setText(str(exc))
            return
        if not found:
            self.status.setText("No ASTRO headset detected")
            self.status_detail.setText("Connect the A50 base station by USB, then scan again.")
            self.devices.addItem("No ASTRO headset found.")
            return
        self.status.setText(f"Found {len(found)} ASTRO device(s)")
        self.status_detail.setText("Known A50 models are identified by USB vendor and product IDs.")
        for device in found:
            item = QListWidgetItem(f"{device.name}\\nUSB {device.usb_id}  •  {device.detail}")
            item.setToolTip(f"Manufacturer: {device.manufacturer}\\nProduct: {device.product}")
            self.devices.addItem(item)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("A50 Command Center")
    app.setWindowIcon(QIcon("assets/a50-command-center.svg"))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
