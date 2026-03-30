"""
SonosWidget – frameless popup card shown near the system tray.

Layout
------
┌─ SonosStream ──────────────── ● ✕ ┐
│  [Living Room           ▼]  [⟳]   │
│  🔊 ══════════════════════  75    │
│              [ ▶ ]  Ready         │
└───────────────────────────────────┘

The widget supports:
  • Dragging by its title area
  • A close (×) button that hides it (tray icon re-opens it)
  • Dynamic LED indicator (grey = idle, green = streaming)
"""

import logging
from typing import Optional

import qtawesome as qta
from PyQt6.QtCore import QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

# ── Catppuccin Mocha palette ──────────────────────────────────────────────────
_BG = "#1e1e2e"
_SURFACE = "#313244"
_BORDER = "#45475a"
_TEXT = "#cdd6f4"
_SUBTEXT = "#6c7086"
_ACCENT = "#89b4fa"
_ACCENT_HOVER = "#b4befe"
_ACCENT_PRESS = "#74c7ec"
_GREEN = "#a6e3a1"


class SonosWidget(QWidget):
    """
    Signals
    -------
    play_clicked()
    pause_clicked()
    volume_changed(int)       – 0–100
    speaker_changed(str)      – display name of selected Sonos speaker
    source_changed(str)       – device_name of selected capture source
    refresh_clicked()         – refresh Sonos speakers
    refresh_sources_clicked() – re-scan audio source devices
    """

    play_clicked = pyqtSignal()
    pause_clicked = pyqtSignal()
    volume_changed = pyqtSignal(int)
    speaker_changed = pyqtSignal(str)
    source_changed = pyqtSignal(str)       # emits device_name (not label)
    refresh_clicked = pyqtSignal()
    refresh_sources_clicked = pyqtSignal()
    direct_mode_toggled = pyqtSignal(bool) # True = route Windows output to CABLE Input

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._is_playing = False
        self._direct_mode = False
        self._drag_pos: Optional[QPoint] = None
        self._build_window()
        self._build_ui()
        self._apply_styles()

    # ── Window flags & shadow ─────────────────────────────────────────────────

    def _build_window(self) -> None:
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(310, 260)   # taller to fit the source row

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setColor(QColor(0, 0, 0, 170))
        shadow.setOffset(0, 6)
        self.setGraphicsEffect(shadow)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(11)

        layout.addLayout(self._make_header())
        layout.addLayout(self._make_speaker_row())
        layout.addLayout(self._make_source_row())
        layout.addLayout(self._make_volume_row())
        layout.addWidget(self._make_level_bar())
        layout.addLayout(self._make_controls_row())

    def _make_header(self) -> QHBoxLayout:
        row = QHBoxLayout()

        title = QLabel("SonosStream")
        title.setObjectName("title")

        self._led = QLabel("●")
        self._led.setObjectName("led")

        close_btn = QPushButton()
        close_btn.setObjectName("closeBtn")
        close_btn.setIcon(qta.icon("fa5s.times", color=_SUBTEXT))
        close_btn.setIconSize(QSize(10, 10))
        close_btn.setFixedSize(22, 22)
        close_btn.setToolTip("Hide")
        close_btn.clicked.connect(self.hide)

        row.addWidget(title)
        row.addStretch()
        row.addWidget(self._led)
        row.addSpacing(4)
        row.addWidget(close_btn)
        return row

    def _make_speaker_row(self) -> QHBoxLayout:
        row = QHBoxLayout()

        self._speaker_combo = QComboBox()
        self._speaker_combo.setObjectName("speakerCombo")
        self._speaker_combo.setPlaceholderText("Discovering speakers…")
        self._speaker_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._speaker_combo.currentTextChanged.connect(self._on_speaker_changed)

        self._refresh_btn = QPushButton()
        self._refresh_btn.setObjectName("iconBtn")
        self._refresh_btn.setIcon(qta.icon("fa5s.sync-alt", color=_SUBTEXT))
        self._refresh_btn.setIconSize(QSize(12, 12))
        self._refresh_btn.setFixedSize(30, 30)
        self._refresh_btn.setToolTip("Refresh speakers")
        self._refresh_btn.clicked.connect(self.refresh_clicked)

        row.addWidget(self._speaker_combo)
        row.addWidget(self._refresh_btn)
        return row

    def _make_source_row(self) -> QHBoxLayout:
        row = QHBoxLayout()

        src_icon = QLabel()
        src_icon.setPixmap(
            qta.icon("fa5s.microphone-alt", color=_SUBTEXT).pixmap(QSize(13, 13))
        )
        src_icon.setToolTip("Capture source (Windows audio output device)")
        src_icon.setFixedWidth(18)

        self._source_combo = QComboBox()
        self._source_combo.setObjectName("speakerCombo")   # reuse same style
        self._source_combo.setPlaceholderText("Scanning audio sources…")
        self._source_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._source_combo.currentIndexChanged.connect(self._on_source_changed)

        self._refresh_src_btn = QPushButton()
        self._refresh_src_btn.setObjectName("iconBtn")
        self._refresh_src_btn.setIcon(qta.icon("fa5s.sync-alt", color=_SUBTEXT))
        self._refresh_src_btn.setIconSize(QSize(12, 12))
        self._refresh_src_btn.setFixedSize(30, 30)
        self._refresh_src_btn.setToolTip("Re-scan audio sources")
        self._refresh_src_btn.clicked.connect(self.refresh_sources_clicked)

        row.addWidget(src_icon)
        row.addWidget(self._source_combo)
        row.addWidget(self._refresh_src_btn)
        return row

    def _make_volume_row(self) -> QHBoxLayout:
        row = QHBoxLayout()

        vol_icon = QLabel()
        vol_icon.setPixmap(
            qta.icon("fa5s.volume-up", color=_SUBTEXT).pixmap(QSize(14, 14))
        )

        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setObjectName("volSlider")
        self._vol_slider.setRange(0, 100)
        self._vol_slider.setValue(50)
        self._vol_slider.valueChanged.connect(self.volume_changed)

        self._vol_label = QLabel("50")
        self._vol_label.setObjectName("volLabel")
        self._vol_label.setFixedWidth(26)
        self._vol_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._vol_slider.valueChanged.connect(lambda v: self._vol_label.setText(str(v)))

        row.addWidget(vol_icon)
        row.addWidget(self._vol_slider)
        row.addSpacing(6)
        row.addWidget(self._vol_label)
        return row

    def _make_level_bar(self) -> QProgressBar:
        self._level_bar = QProgressBar()
        self._level_bar.setObjectName("levelBar")
        self._level_bar.setRange(0, 1000)
        self._level_bar.setValue(0)
        self._level_bar.setTextVisible(False)
        self._level_bar.setFixedHeight(4)
        self._level_bar.setToolTip("Live audio level – should move when sound plays through the capture source")
        return self._level_bar

    def _make_controls_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._play_btn = QPushButton()
        self._play_btn.setObjectName("playBtn")
        self._play_btn.setFixedSize(44, 44)
        self._play_btn.clicked.connect(self._on_play_pause)
        self._refresh_play_icon()

        self._direct_btn = QPushButton("⚡")
        self._direct_btn.setObjectName("directBtn")
        self._direct_btn.setFixedSize(32, 32)
        self._direct_btn.setCheckable(True)
        self._direct_btn.setToolTip(
            "Direct mode: route Windows audio output through\n"
            "VB-Audio CABLE so Sonos is your sole output device.\n"
            "Restores your original output when stopped."
        )
        self._direct_btn.clicked.connect(self._on_direct_toggled)

        self._status_label = QLabel("Ready")
        self._status_label.setObjectName("statusLabel")

        row.addWidget(self._direct_btn)
        row.addStretch()
        row.addWidget(self._play_btn)
        row.addSpacing(12)
        row.addWidget(self._status_label)
        row.addStretch()
        return row

    # ── Styles ────────────────────────────────────────────────────────────────

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            f"""
            QFrame#card {{
                background-color: {_BG};
                border-radius: 14px;
                border: 1px solid {_BORDER};
            }}
            QLabel#title {{
                color: {_TEXT};
                font-size: 13px;
                font-weight: 700;
                font-family: "Segoe UI", "Arial", sans-serif;
                letter-spacing: 0.3px;
            }}
            QLabel#led {{
                color: {_SUBTEXT};
                font-size: 11px;
            }}
            QLabel#led[active="true"] {{
                color: {_GREEN};
            }}
            QPushButton#closeBtn {{
                background: transparent;
                border: none;
                border-radius: 5px;
            }}
            QPushButton#closeBtn:hover {{
                background: {_SURFACE};
            }}
            QComboBox#speakerCombo {{
                background: {_SURFACE};
                color: {_TEXT};
                border: 1px solid {_BORDER};
                border-radius: 7px;
                padding: 5px 8px;
                font-size: 11px;
                font-family: "Segoe UI", sans-serif;
            }}
            QComboBox#speakerCombo::drop-down {{
                border: none;
                width: 18px;
            }}
            QComboBox#speakerCombo QAbstractItemView {{
                background: {_SURFACE};
                color: {_TEXT};
                selection-background-color: {_BORDER};
                border: 1px solid {_BORDER};
                outline: none;
                padding: 2px;
            }}
            QPushButton#iconBtn {{
                background: transparent;
                border: none;
                border-radius: 7px;
                padding: 4px;
            }}
            QPushButton#iconBtn:hover {{
                background: {_SURFACE};
            }}
            QSlider#volSlider::groove:horizontal {{
                height: 3px;
                background: {_SURFACE};
                border-radius: 2px;
            }}
            QSlider#volSlider::sub-page:horizontal {{
                background: {_ACCENT};
                border-radius: 2px;
            }}
            QSlider#volSlider::handle:horizontal {{
                background: {_ACCENT};
                width: 14px;
                height: 14px;
                margin: -6px 0;
                border-radius: 7px;
            }}
            QSlider#volSlider::handle:horizontal:hover {{
                background: {_ACCENT_HOVER};
            }}
            QLabel#volLabel {{
                color: {_SUBTEXT};
                font-size: 11px;
                font-family: "Segoe UI", sans-serif;
            }}
            QPushButton#playBtn {{
                background: {_ACCENT};
                border: none;
                border-radius: 22px;
            }}
            QPushButton#playBtn:hover {{
                background: {_ACCENT_HOVER};
            }}
            QPushButton#playBtn:pressed {{
                background: {_ACCENT_PRESS};
            }}
            QLabel#statusLabel {{
                color: {_SUBTEXT};
                font-size: 11px;
                font-family: "Segoe UI", sans-serif;
            }}
            QProgressBar#levelBar {{
                background: {_SURFACE};
                border: none;
                border-radius: 2px;
            }}
            QPushButton#directBtn {{
                background: {_SURFACE};
                color: {_SUBTEXT};
                border: 1px solid {_BORDER};
                border-radius: 8px;
                font-size: 14px;
            }}
            QPushButton#directBtn:hover {{
                border-color: {_ACCENT};
                color: {_TEXT};
            }}
            QPushButton#directBtn:checked {{
                background: {_ACCENT};
                border-color: {_ACCENT};
                color: {_BG};
            }}
            QProgressBar#levelBar::chunk {{
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #a6e3a1,
                    stop:0.7 #f9e2af,
                    stop:1 #f38ba8
                );
                border-radius: 2px;
            }}
            """
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def set_playing(self, playing: bool) -> None:
        self._is_playing = playing
        self._refresh_play_icon()
        self._led.setProperty("active", "true" if playing else "false")
        self._led.style().unpolish(self._led)
        self._led.style().polish(self._led)

    def set_status(self, text: str) -> None:
        self._status_label.setText(text)

    def set_level(self, level: float) -> None:
        """Update the audio level bar.  level is 0.0–1.0."""
        self._level_bar.setValue(int(level * 1000))

    def set_volume(self, volume: int) -> None:
        self._vol_slider.blockSignals(True)
        self._vol_slider.setValue(volume)
        self._vol_label.setText(str(volume))
        self._vol_slider.blockSignals(False)

    def set_speakers(self, speakers: list[tuple[str, str]]) -> None:
        """Populate the speaker combo; speakers = [(name, ip), …]."""
        prev = self._speaker_combo.currentText()
        self._speaker_combo.blockSignals(True)
        self._speaker_combo.clear()
        for name, ip in speakers:
            self._speaker_combo.addItem(name, ip)
        idx = self._speaker_combo.findText(prev)
        self._speaker_combo.setCurrentIndex(max(idx, 0))
        self._speaker_combo.blockSignals(False)

    def set_sources(self, sources: list[tuple[str, str]]) -> None:
        """
        Populate the capture-source combo.
        sources = [(label, device_name), …]  where device_name is the
        soundcard speaker name (or DEFAULT_SOURCE_ID for system default).
        """
        prev_data = self._source_combo.currentData()
        self._source_combo.blockSignals(True)
        self._source_combo.clear()
        for label, device_name in sources:
            self._source_combo.addItem(label, device_name)
        # Try to restore previous selection by device_name
        restore_idx = 0
        if prev_data is not None:
            for i in range(self._source_combo.count()):
                if self._source_combo.itemData(i) == prev_data:
                    restore_idx = i
                    break
        self._source_combo.setCurrentIndex(restore_idx)
        self._source_combo.blockSignals(False)

    def set_direct_available(self, available: bool) -> None:
        """Show or hide the Direct button depending on whether CABLE is installed."""
        self._direct_btn.setVisible(available)

    def set_direct_mode(self, enabled: bool) -> None:
        """Programmatically set Direct mode state (e.g. on error/restore)."""
        self._direct_btn.setChecked(enabled)
        self._direct_mode = enabled
        self._source_combo.setEnabled(not enabled)
        self._refresh_src_btn.setEnabled(not enabled)

    def current_source_id(self) -> str:
        """Return the device_name of the currently selected source."""
        data = self._source_combo.currentData()
        from .audio_capture import DEFAULT_SOURCE_ID
        return data if data is not None else DEFAULT_SOURCE_ID

    def position_near_tray(self, tray_rect) -> None:
        """Move the widget above the system tray icon."""
        screen = self.screen().availableGeometry() if self.screen() else None
        cx = tray_rect.center().x() - self.width() // 2
        y = tray_rect.top() - self.height() - 10
        if screen:
            cx = max(screen.left() + 8, min(cx, screen.right() - self.width() - 8))
            y = max(screen.top() + 8, min(y, screen.bottom() - self.height() - 8))
        self.move(cx, y)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _refresh_play_icon(self) -> None:
        icon_name = "fa5s.pause" if self._is_playing else "fa5s.play"
        self._play_btn.setIcon(qta.icon(icon_name, color=_BG))
        self._play_btn.setIconSize(QSize(18, 18))

    def _on_play_pause(self) -> None:
        if self._is_playing:
            self.pause_clicked.emit()
        else:
            self.play_clicked.emit()

    def _on_speaker_changed(self, name: str) -> None:
        if name:
            self.speaker_changed.emit(name)

    def _on_source_changed(self, index: int) -> None:
        device_name = self._source_combo.itemData(index)
        if device_name is not None:
            self.source_changed.emit(device_name)

    def _on_direct_toggled(self, checked: bool) -> None:
        self._direct_mode = checked
        self.direct_mode_toggled.emit(checked)
        # Lock source combo in Direct mode (CABLE is auto-selected by tray.py)
        self._source_combo.setEnabled(not checked)
        self._refresh_src_btn.setEnabled(not checked)

    # ── Drag support ──────────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)
