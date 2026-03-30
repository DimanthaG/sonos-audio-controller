"""
SonosTrayApp – top-level orchestrator.

Responsibilities
----------------
• System tray icon + context menu
• Showing/hiding SonosWidget near the tray
• Wiring AudioCaptureThread → StreamServer → Sonos playback
• Periodic health check (speaker connectivity)
• Windows startup registry toggle
"""

import logging
from typing import Optional

import qtawesome as qta
from PyQt6.QtCore import QEvent, QObject, QTimer
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu

from .audio_capture import (
    AudioCaptureThread,
    AudioSourceScanThread,
    DEFAULT_SOURCE_ID,
)
from .firewall import add_rule, add_rule_elevated, rule_exists
from .sonos_manager import SonosController, SonosDiscoveryThread
from .startup import add_to_startup, is_in_startup, remove_from_startup
from .stream_server import StreamServer
from .widget import SonosWidget
from .windows_audio import find_cable_device, get_default_render_id, set_default_render

logger = logging.getLogger(__name__)


# ── Outside-click filter ──────────────────────────────────────────────────────

class _OutsideClickFilter(QObject):
    """
    Application-level event filter: hides the widget when the user clicks
    anywhere outside it, but correctly ignores combo-box drop-down popups.
    """

    def __init__(self, widget: SonosWidget) -> None:
        super().__init__()
        self._widget = widget

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress:
            if self._widget.isVisible():
                # A combo drop-down (or other popup) is active – don't hide yet
                if QApplication.activePopupWidget() is not None:
                    return False
                pos = event.globalPosition().toPoint()
                if not self._widget.geometry().contains(pos):
                    self._widget.hide()
        return False  # never consume the event


# ── Tray application ──────────────────────────────────────────────────────────

class SonosTrayApp:
    """Owns every component; kept alive by main.py holding a reference."""

    def __init__(self, app: QApplication) -> None:
        self._app = app
        self._is_streaming = False
        self._speakers: list[tuple[str, str, object]] = []
        self._selected_source: str = DEFAULT_SOURCE_ID   # device_name to capture

        # Core services (order matters for signal wiring below)
        self._sonos = SonosController()
        self._stream_server = StreamServer(port=5000)
        self._audio_thread: Optional[AudioCaptureThread] = None
        self._discovery_thread: Optional[SonosDiscoveryThread] = None
        self._source_scan_thread: Optional[AudioSourceScanThread] = None

        # Direct mode state
        self._direct_mode = False
        self._cable_loopback_name: Optional[str] = None   # pyaudio loopback name
        self._cable_win_id: Optional[str] = None          # Windows IMMDevice ID
        self._prev_win_output_id: Optional[str] = None    # restored on stop

        # Build UI
        self._setup_tray()
        self._widget = SonosWidget()
        self._wire_widget_signals()

        # Outside-click filter
        self._click_filter = _OutsideClickFilter(self._widget)
        app.installEventFilter(self._click_filter)

        # Start HTTP stream server
        self._stream_server.start()

        # Try to open the firewall port silently; warn once if it can't be done
        QTimer.singleShot(1_500, self._check_firewall)

        # Kick off initial speaker discovery + source scan in parallel
        self._discover_speakers()
        self._scan_sources()

        # Detect CABLE device; enable Direct button if present
        QTimer.singleShot(500, self._detect_cable)

        # Periodic health check every 10 s
        self._health_timer = QTimer()
        self._health_timer.timeout.connect(self._health_check)
        self._health_timer.start(10_000)

    # ── Tray setup ────────────────────────────────────────────────────────────

    def _setup_tray(self) -> None:
        icon = qta.icon("fa5s.broadcast-tower", color="white")
        self._tray = QSystemTrayIcon(icon)
        self._tray.setToolTip("SonosStream – stream PC audio to Sonos")

        menu = QMenu()

        show_action = menu.addAction("Show / Hide")
        show_action.triggered.connect(self._toggle_widget)

        menu.addSeparator()

        self._startup_action = menu.addAction("Run at Startup")
        self._startup_action.setCheckable(True)
        self._startup_action.setChecked(is_in_startup())
        self._startup_action.toggled.connect(self._on_startup_toggled)

        fw_action = menu.addAction("Fix Firewall (Port 5000)  🛡")
        fw_action.triggered.connect(self._fix_firewall_elevated)

        test_action = menu.addAction("Test Stream in Browser  🔗")
        test_action.triggered.connect(self._open_stream_in_browser)

        menu.addSeparator()

        quit_action = menu.addAction("Quit SonosStream")
        quit_action.triggered.connect(self._quit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    # ── Signal wiring ─────────────────────────────────────────────────────────

    def _wire_widget_signals(self) -> None:
        w = self._widget
        w.play_clicked.connect(self._start_streaming)
        w.pause_clicked.connect(self._stop_streaming)
        w.volume_changed.connect(self._on_volume_changed)
        w.speaker_changed.connect(self._on_speaker_changed)
        w.source_changed.connect(self._on_source_changed)
        w.refresh_clicked.connect(self._discover_speakers)
        w.refresh_sources_clicked.connect(self._scan_sources)
        w.direct_mode_toggled.connect(self._on_direct_mode_toggled)
        # Direct button hidden by default until CABLE is detected
        w.set_direct_available(False)

    # ── Tray interactions ─────────────────────────────────────────────────────

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_widget()

    def _toggle_widget(self) -> None:
        if self._widget.isVisible():
            self._widget.hide()
        else:
            tray_geo = self._tray.geometry()
            self._widget.position_near_tray(tray_geo)
            self._widget.show()
            self._widget.raise_()
            self._widget.activateWindow()

    # ── Speaker discovery ─────────────────────────────────────────────────────

    def _discover_speakers(self) -> None:
        self._widget.set_status("Discovering…")
        thread = SonosDiscoveryThread()
        thread.speakers_found.connect(self._on_speakers_found)
        thread.error_occurred.connect(self._on_discovery_error)
        # Keep a reference so Qt doesn't GC the thread before it finishes
        self._discovery_thread = thread
        thread.start()

    def _on_speakers_found(self, speakers: list) -> None:
        self._speakers = speakers
        self._widget.set_speakers([(n, ip) for n, ip, _ in speakers])
        self._widget.set_status(f"{len(speakers)} speaker(s) found")

        # Auto-select first speaker if none chosen yet
        if speakers and self._sonos.get_device() is None:
            _name, _ip, device = speakers[0]
            self._sonos.set_device(device)
            self._widget.set_volume(self._sonos.get_volume())
            logger.info("Auto-selected speaker: %s", _name)

    def _on_discovery_error(self, error: str) -> None:
        logger.warning("Discovery: %s", error)
        self._widget.set_status("No speakers found")
        self._notify("SonosStream", error)

    def _on_speaker_changed(self, name: str) -> None:
        for spk_name, _ip, device in self._speakers:
            if spk_name == name:
                self._sonos.set_device(device)
                self._widget.set_volume(self._sonos.get_volume())
                logger.info("Active speaker → %s", name)
                return

    # ── Direct mode ───────────────────────────────────────────────────────────

    def _detect_cable(self) -> None:
        """Check for VB-Audio CABLE and enable the Direct button if found."""
        name, win_id = find_cable_device()
        if name and win_id:
            self._cable_loopback_name = name
            self._cable_win_id = win_id
            self._widget.set_direct_available(True)
            logger.info("CABLE detected: %s", name)
        else:
            self._widget.set_direct_available(False)
            logger.info("CABLE not found – Direct mode unavailable")

    def _on_direct_mode_toggled(self, enabled: bool) -> None:
        self._direct_mode = enabled
        if enabled:
            if not self._cable_win_id:
                self._notify(
                    "SonosStream – Direct Mode",
                    "VB-Audio CABLE not found. Install it from vb-audio.com.",
                )
                self._widget.set_direct_mode(False)
                self._direct_mode = False
                return
            # Save current Windows default output so we can restore it later
            self._prev_win_output_id = get_default_render_id()
            # Switch Windows output to CABLE
            if set_default_render(self._cable_win_id):
                # Select CABLE loopback as capture source
                self._selected_source = self._cable_loopback_name
                self._widget.set_status("Direct: CABLE → Sonos")
                logger.info("Direct mode ON – Windows output → CABLE")
                # Restart capture if already streaming
                if self._is_streaming:
                    self._start_streaming()
            else:
                self._notify(
                    "SonosStream – Direct Mode",
                    "Could not switch Windows audio output. "
                    "Try running as Administrator.",
                )
                self._widget.set_direct_mode(False)
                self._direct_mode = False
        else:
            self._restore_windows_output()
            self._selected_source = DEFAULT_SOURCE_ID
            self._widget.set_status("Direct mode off")
            logger.info("Direct mode OFF – Windows output restored")

    def _restore_windows_output(self) -> None:
        """Restore Windows default audio output to what it was before Direct mode."""
        if self._prev_win_output_id:
            set_default_render(self._prev_win_output_id)
            self._prev_win_output_id = None
            logger.info("Windows default audio output restored")

    # ── Audio source scan ─────────────────────────────────────────────────────

    def _scan_sources(self) -> None:
        self._source_scan_thread = AudioSourceScanThread()
        self._source_scan_thread.sources_found.connect(self._on_sources_found)
        self._source_scan_thread.start()

    def _on_sources_found(self, sources: list) -> None:
        self._widget.set_sources(sources)
        logger.info("Audio sources populated: %d", len(sources))

    def _on_source_changed(self, device_name: str) -> None:
        self._selected_source = device_name
        logger.info("Capture source → %s", device_name)
        # If already streaming, restart capture with the new source immediately
        if self._is_streaming:
            self._start_streaming()

    # ── Streaming control ─────────────────────────────────────────────────────

    def _start_streaming(self) -> None:
        if not self._sonos.get_device():
            self._widget.set_status("No speaker selected")
            self._notify("SonosStream", "Please select a Sonos speaker first.")
            return

        # Stop any previous capture thread
        self._stop_audio_thread()

        # Start fresh audio capture from the selected source device
        self._audio_thread = AudioCaptureThread(device_name=self._selected_source)
        self._audio_thread.audio_chunk.connect(self._stream_server.push_audio)
        self._audio_thread.level_changed.connect(self._widget.set_level)
        self._audio_thread.error_occurred.connect(self._on_audio_error)
        self._audio_thread.status_changed.connect(self._widget.set_status)
        self._audio_thread.start()

        url = self._stream_server.get_stream_url()
        logger.info("Starting stream → %s  (source=%s)", url, self._selected_source)

        if self._sonos.play_stream(url):
            self._is_streaming = True
            self._widget.set_playing(True)
            self._widget.set_status("Connecting…")
            # Verify Sonos is actually in PLAYING state after a short delay
            QTimer.singleShot(4_000, self._verify_playback)
        else:
            self._widget.set_status("Failed to start")
            self._notify("SonosStream", "Could not send stream URL to Sonos.")
            self._stop_audio_thread()

    def _stop_streaming(self) -> None:
        self._stop_audio_thread()
        self._sonos.pause()
        self._is_streaming = False
        self._widget.set_playing(False)
        self._widget.set_level(0.0)
        self._widget.set_status("Stopped")
        # In Direct mode, restore the original Windows audio output
        if self._direct_mode:
            self._restore_windows_output()

    def _stop_audio_thread(self) -> None:
        if self._audio_thread and self._audio_thread.isRunning():
            self._audio_thread.stop_capture()
        self._audio_thread = None

    # ── Event handlers ────────────────────────────────────────────────────────

    def _on_volume_changed(self, volume: int) -> None:
        self._sonos.set_volume(volume)

    def _on_audio_error(self, error: str) -> None:
        logger.error("Audio error: %s", error)
        self._notify("SonosStream – Audio Error", error)
        self._is_streaming = False
        self._widget.set_playing(False)
        self._widget.set_status("Audio error")

    def _health_check(self) -> None:
        if self._is_streaming and not self._sonos.is_connected():
            self._is_streaming = False
            self._widget.set_playing(False)
            self._widget.set_status("Speaker disconnected")
            self._notify(
                "SonosStream",
                "Speaker disconnected. Attempting to rediscover…",
            )
            self._discover_speakers()

    def _verify_playback(self) -> None:
        """
        Called 4 s after pressing ▶.  If Sonos isn't PLAYING yet, we almost
        certainly have a firewall / network connectivity problem.
        """
        if not self._is_streaming:
            return
        state = self._sonos.get_transport_state()
        logger.info("Playback verification: transport state = %s", state)
        if state in ("PLAYING", "TRANSITIONING"):
            self._widget.set_status("Streaming…")
            return

        url = self._stream_server.get_stream_url()
        self._widget.set_status("⚠ Sonos not playing – see tray menu")
        self._notify(
            "SonosStream – No sound?",
            f"Sonos state: {state}\n"
            f"Stream URL: {url}\n"
            "Right-click the tray icon → Fix Firewall (Port 5000).",
        )

    # ── Firewall helpers ──────────────────────────────────────────────────────

    def _check_firewall(self) -> None:
        """
        Silently attempt to add the firewall rule without elevation.
        Works if the process already has admin rights (e.g. user ran the app
        as admin or the rule already exists).  Otherwise shows a one-time hint.
        """
        if rule_exists(self._stream_server.port):
            logger.info("Firewall rule already present.")
            return
        ok = add_rule(self._stream_server.port, elevate=False)
        if not ok:
            logger.info(
                "Could not add firewall rule without elevation – will prompt on first failure."
            )

    def _fix_firewall_elevated(self) -> None:
        """Trigger a UAC prompt to add the inbound rule as Administrator."""
        self._widget.set_status("Adding firewall rule…")
        add_rule_elevated(self._stream_server.port)
        self._notify(
            "SonosStream – Firewall",
            "Firewall rule added for port 5000. Try streaming again.",
        )
        self._widget.set_status("Firewall rule added. Try ▶ again.")

    def _open_stream_in_browser(self) -> None:
        """Open the stream URL in the default browser so the user can verify it works."""
        import webbrowser
        url = self._stream_server.get_stream_url()
        webbrowser.open(url)
        self._notify("SonosStream", f"Opened stream in browser:\n{url}")

    # ── Startup registry ──────────────────────────────────────────────────────

    def _on_startup_toggled(self, checked: bool) -> None:
        if checked:
            add_to_startup()
        else:
            remove_from_startup()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _notify(self, title: str, message: str) -> None:
        self._tray.showMessage(
            title,
            message,
            QSystemTrayIcon.MessageIcon.Information,
            6_000,
        )

    def _quit(self) -> None:
        self._stop_audio_thread()
        self._sonos.pause()
        self._health_timer.stop()
        if self._direct_mode:
            self._restore_windows_output()
        self._app.quit()
