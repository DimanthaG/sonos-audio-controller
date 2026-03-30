"""
AudioCaptureThread – WASAPI loopback via pyaudiowpatch.

pyaudiowpatch is a PyAudio fork that adds proper WASAPI loopback support on
Windows via get_loopback_device_info_generator() and get_loopback_device_info().

Source scan:  enumerates loopback devices by NAME ONLY (never opens any
              stream) – opening inactive virtual devices can hang indefinitely.

Capture:      opens a single InputStream on the user-selected loopback device
              at its native sample rate, then resamples to 44 100 Hz for the
              WAV stream if necessary.
"""

import logging
import threading
from typing import Optional

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

from .stream_server import CHANNELS, CHUNK_FRAMES, SAMPLE_RATE

logger = logging.getLogger(__name__)

DEFAULT_SOURCE_LABEL = "Default System Output"
DEFAULT_SOURCE_ID    = "__default__"

_SILENCE_THRESHOLD = 0.001
SILENCE_WARN_SECS  = 10
_OPEN_TIMEOUT      = 5.0    # seconds before we declare p.open() hung


# ── helpers ───────────────────────────────────────────────────────────────────

def _resample(data: np.ndarray, from_rate: int, to_rate: int) -> np.ndarray:
    if from_rate == to_rate:
        return data
    n_in  = data.shape[0]
    n_out = max(1, int(round(n_in * to_rate / from_rate)))
    xs_in = np.arange(n_in, dtype=np.float64)
    xs_out = np.linspace(0.0, n_in - 1, n_out)
    cols = [np.interp(xs_out, xs_in, data[:, ch]) for ch in range(data.shape[1])]
    return np.column_stack(cols).astype(np.float32)


def _to_stereo(data: np.ndarray) -> np.ndarray:
    """Ensure the array is (N, 2) by mixing down or duplicating channels."""
    if data.ndim == 1:
        data = data[:, np.newaxis]
    if data.shape[1] == 1:
        return np.hstack([data, data])
    if data.shape[1] == 2:
        return data
    # > 2 channels: mix all to stereo (take first two for simplicity)
    return data[:, :2].copy()


def _open_with_timeout(p, kwargs: dict, timeout: float):
    """
    Call p.open(**kwargs) from a daemon thread.
    Returns (stream, None) on success, or (None, error_message) on failure/timeout.
    p.open() can block indefinitely on inactive loopback devices, hence the thread.
    """
    result: dict = {}

    def _worker():
        try:
            result["stream"] = p.open(**kwargs)
        except Exception as exc:
            result["error"] = str(exc)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        return None, f"Timed out after {timeout:.0f}s – device may be inactive"
    if "error" in result:
        return None, result["error"]
    return result.get("stream"), None


# ── Source scanner (enumerate only, never opens streams) ──────────────────────

class AudioSourceScanThread(QThread):
    """
    Enumerates loopback device names via pyaudiowpatch WITHOUT opening any
    stream (opening inactive virtual devices can hang).

    Signals
    -------
    sources_found(list[tuple[label, loopback_device_name]])
    """

    sources_found = pyqtSignal(list)

    def run(self) -> None:
        results: list[tuple[str, str]] = [(DEFAULT_SOURCE_LABEL, DEFAULT_SOURCE_ID)]
        try:
            import pyaudiowpatch as pa
            p = pa.PyAudio()
            try:
                for dev in p.get_loopback_device_info_generator():
                    raw_name: str = dev["name"]
                    # Strip the "[Loopback]" suffix for a cleaner display label
                    label = raw_name.replace(" [Loopback]", "").strip()
                    results.append((label, raw_name))   # store raw_name for lookup
            finally:
                p.terminate()
        except Exception as exc:
            logger.warning("Source scan error: %s", exc)

        logger.info("Audio sources found: %d", len(results))
        self.sources_found.emit(results)


# ── Capture thread ────────────────────────────────────────────────────────────

class AudioCaptureThread(QThread):
    """
    Opens a WASAPI loopback InputStream and emits int16 stereo PCM at 44 100 Hz.

    device_name should be the raw loopback device name as returned by
    pyaudiowpatch (e.g. "Headset Earphone (CORSAIR HS80…) [Loopback]"),
    or DEFAULT_SOURCE_ID to follow the system default output.

    Signals
    -------
    audio_chunk(bytes)    – int16 LE stereo PCM at SAMPLE_RATE
    level_changed(float)  – RMS 0.0–1.0 for the UI meter
    error_occurred(str)
    status_changed(str)
    """

    audio_chunk    = pyqtSignal(bytes)
    level_changed  = pyqtSignal(float)
    error_occurred = pyqtSignal(str)
    status_changed = pyqtSignal(str)

    def __init__(self, device_name: Optional[str] = None, parent=None) -> None:
        super().__init__(parent)
        self._active = True
        self._device_name: Optional[str] = (
            None
            if (device_name is None or device_name == DEFAULT_SOURCE_ID)
            else device_name
        )

    # ── Entry point ───────────────────────────────────────────────────────────

    def run(self) -> None:
        try:
            import pyaudiowpatch as pa
        except ImportError:
            self.error_occurred.emit(
                "pyaudiowpatch is not installed.\n"
                "Run:  pip install pyaudiowpatch"
            )
            return

        p = pa.PyAudio()
        stream = None
        try:
            # ── Resolve loopback device info ───────────────────────────────
            dev = self._resolve_device(p, pa)
            if dev is None:
                return   # error already emitted

            idx        = int(dev["index"])
            native_ch  = int(dev["maxInputChannels"])
            native_rate = int(dev["defaultSampleRate"])
            raw_name   = dev["name"]
            label      = raw_name.replace(" [Loopback]", "").strip()
            short_label = (label[:27] + "…") if len(label) > 28 else label

            logger.info(
                "Loopback: %s  idx=%d  ch=%d  rate=%d Hz",
                raw_name, idx, native_ch, native_rate,
            )

            # ── Open the stream with a timeout ─────────────────────────────
            stream, err = _open_with_timeout(
                p,
                {
                    "format": pa.paFloat32,
                    "channels": native_ch,
                    "rate": native_rate,
                    "input": True,
                    "input_device_index": idx,
                    "frames_per_buffer": CHUNK_FRAMES,
                },
                timeout=_OPEN_TIMEOUT,
            )
            if stream is None:
                self.error_occurred.emit(
                    f"Cannot open loopback on '{label}':\n{err}\n\n"
                    "Try selecting a different source."
                )
                return

            logger.info("Stream opened at %d Hz (%d ch)", native_rate, native_ch)
            self.status_changed.emit(f"Capturing: {short_label}")

            # ── Recording loop ─────────────────────────────────────────────
            silent_chunks   = 0
            chunks_per_sec  = max(1, native_rate // CHUNK_FRAMES)
            silence_warn_at = SILENCE_WARN_SECS * chunks_per_sec
            warned_silent   = False

            stream.start_stream()
            while self._active:
                raw_bytes = stream.read(CHUNK_FRAMES, exception_on_overflow=False)
                raw = np.frombuffer(raw_bytes, dtype=np.float32)
                # Reshape to (frames, channels)
                raw = raw.reshape(-1, native_ch)

                # ── Level (RMS across all channels) ───────────────────────
                rms = float(np.sqrt(np.mean(raw ** 2)))
                self.level_changed.emit(min(rms * 4.0, 1.0))

                # ── Silence tracking ──────────────────────────────────────
                if rms < _SILENCE_THRESHOLD:
                    silent_chunks += 1
                    if silent_chunks >= silence_warn_at and not warned_silent:
                        warned_silent = True
                        self.status_changed.emit(
                            f"⚠ Silence – play audio on: {short_label}"
                        )
                else:
                    if warned_silent:
                        self.status_changed.emit(f"Capturing: {short_label}")
                    silent_chunks = 0
                    warned_silent = False

                # ── Mix to stereo ─────────────────────────────────────────
                stereo = _to_stereo(raw)

                # ── Resample to 44 100 Hz if needed ──────────────────────
                if native_rate != SAMPLE_RATE:
                    stereo = _resample(stereo, native_rate, SAMPLE_RATE)

                # ── Emit PCM ──────────────────────────────────────────────
                pcm_i16 = (np.clip(stereo, -1.0, 1.0) * 32_767).astype(np.int16)
                self.audio_chunk.emit(pcm_i16.tobytes())

        except Exception as exc:
            if self._active:
                logger.exception("Audio capture error")
                self.error_occurred.emit(f"Audio capture error: {exc}")
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            p.terminate()
            self.level_changed.emit(0.0)
            self.status_changed.emit("Stopped")
            logger.info("Audio capture stopped.")

    # ── Device resolution ─────────────────────────────────────────────────────

    def _resolve_device(self, p, pa) -> Optional[dict]:
        """Return the loopback device info dict, or None (error emitted)."""
        loopback_devs = list(p.get_loopback_device_info_generator())

        if self._device_name is None:
            # Match against the default WASAPI output device
            try:
                wasapi_info  = p.get_host_api_info_by_type(pa.paWASAPI)
                default_out  = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
                default_name = default_out["name"]
            except Exception as exc:
                self.error_occurred.emit(f"Cannot get default output: {exc}")
                return None

            # Find loopback whose name contains the default output name
            for dev in loopback_devs:
                if default_name in dev["name"]:
                    return dev

            # Fallback: first available loopback
            if loopback_devs:
                logger.warning(
                    "Default output '%s' has no matching loopback; using %s",
                    default_name, loopback_devs[0]["name"],
                )
                return loopback_devs[0]

            self.error_occurred.emit("No WASAPI loopback devices found.")
            return None

        # Named device: match raw loopback name stored in _device_name
        for dev in loopback_devs:
            if dev["name"] == self._device_name:
                return dev

        # Fallback: partial match (strip [Loopback] suffix)
        stripped = self._device_name.replace(" [Loopback]", "").strip()
        for dev in loopback_devs:
            if stripped in dev["name"] or dev["name"].replace(" [Loopback]", "").strip() == stripped:
                return dev

        self.error_occurred.emit(
            f"Loopback device not found: {self._device_name!r}\n"
            "Refresh the source list and try again."
        )
        return None

    # ── Public API ────────────────────────────────────────────────────────────

    def stop_capture(self) -> None:
        self._active = False
        self.wait(3_000)
