"""
Sonos integration via SoCo.

SonosDiscoveryThread  – runs soco.discover() off the main thread.
SonosController       – thread-safe wrapper around the active SoCo device.
"""

import logging
import threading

from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


# ── Discovery ─────────────────────────────────────────────────────────────────

class SonosDiscoveryThread(QThread):
    """
    Discovers Sonos players on the LAN and emits the result as a signal.

    Signals
    -------
    speakers_found(list)   – list[tuple[str, str, SoCo]]  (name, ip, device)
    error_occurred(str)    – description of what went wrong
    """

    speakers_found = pyqtSignal(list)
    error_occurred = pyqtSignal(str)

    def run(self) -> None:
        try:
            import soco

            devices = soco.discover(timeout=5) or []
            if not devices:
                self.error_occurred.emit("No Sonos speakers found on the network.")
                return

            result = sorted(
                [(d.player_name, d.ip_address, d) for d in devices],
                key=lambda t: t[0].lower(),
            )
            logger.info("Discovered %d Sonos speaker(s): %s", len(result), [n for n, *_ in result])
            self.speakers_found.emit(result)

        except Exception as exc:
            logger.exception("Sonos discovery failed")
            self.error_occurred.emit(f"Discovery error: {exc}")


# ── Controller ────────────────────────────────────────────────────────────────

class SonosController:
    """
    Thread-safe façade around a single SoCo device.
    All public methods are safe to call from any thread.
    """

    def __init__(self) -> None:
        self._device = None
        self._lock = threading.Lock()

    # ── Device management ─────────────────────────────────────────────────────

    def set_device(self, device) -> None:
        with self._lock:
            self._device = device

    def get_device(self):
        with self._lock:
            return self._device

    def is_connected(self) -> bool:
        with self._lock:
            if self._device is None:
                return False
            try:
                _ = self._device.player_name
                return True
            except Exception:
                return False

    # ── Transport ─────────────────────────────────────────────────────────────

    def play_stream(self, url: str, title: str = "SonosStream – PC Audio") -> bool:
        """Tell the speaker to play the given HTTP stream URL."""
        with self._lock:
            if self._device is None:
                return False
            try:
                # force_radio=True uses the x-rincon-mp3radio:// URI scheme which
                # tells Sonos this is a live radio stream (no seeking, no file size).
                # This results in slightly lower initial buffering than a file URI.
                self._device.play_uri(url, title=title, force_radio=True)
                logger.info("play_uri(force_radio) → %s", url)
                return True
            except Exception as exc:
                logger.error("play_stream() failed: %s", exc)
                return False

    def play(self) -> bool:
        with self._lock:
            if self._device is None:
                return False
            try:
                self._device.play()
                return True
            except Exception as exc:
                logger.warning("play() failed: %s", exc)
                return False

    def pause(self) -> bool:
        with self._lock:
            if self._device is None:
                return False
            try:
                self._device.pause()
                return True
            except Exception as exc:
                logger.warning("pause() failed: %s", exc)
                return False

    # ── Volume ────────────────────────────────────────────────────────────────

    def set_volume(self, volume: int) -> bool:
        """Set speaker volume in the range [0, 100]."""
        with self._lock:
            if self._device is None:
                return False
            try:
                self._device.volume = max(0, min(100, volume))
                return True
            except Exception as exc:
                logger.warning("set_volume(%d) failed: %s", volume, exc)
                return False

    def get_volume(self) -> int:
        with self._lock:
            if self._device is None:
                return 50
            try:
                return int(self._device.volume)
            except Exception:
                return 50

    # ── State ─────────────────────────────────────────────────────────────────

    def get_transport_state(self) -> str:
        """Returns 'PLAYING', 'PAUSED_PLAYBACK', 'STOPPED', etc."""
        with self._lock:
            if self._device is None:
                return "STOPPED"
            try:
                info = self._device.get_current_transport_info()
                return info.get("current_transport_state", "STOPPED")
            except Exception:
                return "STOPPED"
