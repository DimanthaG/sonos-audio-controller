"""
HTTP streaming server – serves captured PC audio as an MP3 stream.

Uses Python's built-in http.server (NOT Flask) with HTTP/1.0 so responses are
plain byte streams without Transfer-Encoding: chunked.

MP3 is used instead of WAV because Sonos handles HTTP MP3 streams reliably –
it does NOT require a file-size header and self-synchronises on every frame.
WAV streaming (RIFF 0xFFFFFFFF) causes Sonos to stay stuck in TRANSITIONING.

Each new /stream.mp3 client gets its own lameenc Encoder + subscriber queue so
multiple clients can connect simultaneously (e.g. browser test + Sonos).

Architecture
------------
AudioBroadcaster  – one producer (AudioCaptureThread), N consumer queues.
StreamServer      – owns the broadcaster and a ThreadingHTTPServer.
"""

import http.server
import json
import logging
import queue
import socket
import socketserver
import struct
import threading
from typing import Dict

logger = logging.getLogger(__name__)

# ── Audio format constants ─────────────────────────────────────────────────────
SAMPLE_RATE:   int = 44_100
CHANNELS:      int = 2
SAMPLE_WIDTH:  int = 2          # bytes – 16-bit PCM
CHUNK_FRAMES:  int = 512        # frames per capture block (11.6 ms – keep small for low latency)
CHUNK_BYTES:   int = CHUNK_FRAMES * CHANNELS * SAMPLE_WIDTH
_SILENCE:      bytes = bytes(CHUNK_BYTES)

_MP3_BITRATE:  int = 128        # kbps
_MP3_QUALITY:  int = 7          # 2=best/slowest  7=fast/good-enough – lower means less encode delay


# ── Helpers ────────────────────────────────────────────────────────────────────

def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# ── Broadcaster ────────────────────────────────────────────────────────────────

class AudioBroadcaster:
    """Fan-out hub: push() once → every subscriber queue gets a copy."""

    def __init__(self, queue_maxsize: int = 10) -> None:
        self._lock        = threading.Lock()
        self._subscribers: Dict[int, queue.Queue] = {}
        self._next_id     = 0
        self._maxsize     = queue_maxsize

    def subscribe(self) -> tuple[int, "queue.Queue[bytes]"]:
        with self._lock:
            sid = self._next_id
            self._next_id += 1
            q: queue.Queue[bytes] = queue.Queue(maxsize=self._maxsize)
            self._subscribers[sid] = q
            logger.debug("New subscriber #%d  (total: %d)", sid, len(self._subscribers))
            return sid, q

    def unsubscribe(self, sid: int) -> None:
        with self._lock:
            self._subscribers.pop(sid, None)
            logger.debug("Subscriber #%d removed  (remaining: %d)", sid, len(self._subscribers))

    def push(self, chunk: bytes) -> None:
        with self._lock:
            for q in self._subscribers.values():
                if q.full():
                    # Drain the entire queue so the subscriber gets only fresh audio
                    while not q.empty():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            break
                try:
                    q.put_nowait(chunk)
                except queue.Full:
                    pass


# ── HTTP handler ───────────────────────────────────────────────────────────────

class _AudioHandler(http.server.BaseHTTPRequestHandler):
    """
    GET /stream.mp3  → continuous MP3 stream (Sonos-compatible)
    GET /stream.wav  → redirect to /stream.mp3  (backwards compat)
    GET /health      → JSON status
    """

    protocol_version = "HTTP/1.0"
    broadcaster: AudioBroadcaster
    stream_url: str

    def do_GET(self) -> None:       # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/stream.mp3", "/stream.wav"):
            self._handle_stream()
        elif path == "/health":
            self._handle_health()
        else:
            self.send_error(404)

    def _handle_stream(self) -> None:
        try:
            import lameenc
        except ImportError:
            self.send_error(500, "lameenc not installed")
            return

        sid, sub_q = self.broadcaster.subscribe()
        logger.info("Client connected: %s  sub_id=%d", self.client_address[0], sid)

        # Per-client MP3 encoder (lameenc is NOT thread-safe across instances,
        # but each client gets its own instance so that's fine)
        enc = lameenc.Encoder()
        enc.set_bit_rate(_MP3_BITRATE)
        enc.set_in_sample_rate(SAMPLE_RATE)
        enc.set_channels(CHANNELS)
        enc.set_quality(_MP3_QUALITY)

        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.end_headers()

            while True:
                try:
                    pcm = sub_q.get(timeout=0.1)
                except queue.Empty:
                    pcm = _SILENCE

                mp3 = enc.encode(pcm)
                if mp3:
                    self.wfile.write(mp3)
                    self.wfile.flush()

        except (BrokenPipeError, ConnectionResetError, OSError):
            logger.info("Client %s disconnected (sub_id=%d)", self.client_address[0], sid)
        except Exception as exc:
            logger.warning("Stream error sub_id=%d: %s", sid, exc)
        finally:
            try:
                tail = enc.flush()
                if tail:
                    self.wfile.write(tail)
            except Exception:
                pass
            self.broadcaster.unsubscribe(sid)

    def _handle_health(self) -> None:
        body = json.dumps({
            "status":             "ok",
            "stream_url":         self.stream_url,
            "sample_rate":        SAMPLE_RATE,
            "channels":           CHANNELS,
            "bitrate_kbps":       _MP3_BITRATE,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:    # noqa: N802
        pass


# ── Stream server ──────────────────────────────────────────────────────────────

class StreamServer:

    def __init__(self, port: int = 5000) -> None:
        self.port        = port
        self.broadcaster = AudioBroadcaster()
        self._server: socketserver.ThreadingTCPServer | None = None
        self._thread: threading.Thread | None = None

    _push_count = 0

    def push_audio(self, chunk: bytes) -> None:
        """Slot – connected to AudioCaptureThread.audio_chunk signal."""
        self.broadcaster.push(chunk)
        self.__class__._push_count += 1
        if self.__class__._push_count % 100 == 1:
            subs = len(self.broadcaster._subscribers)
            logger.debug("push_audio #%d  subscribers=%d  chunk_len=%d",
                         self.__class__._push_count, subs, len(chunk))

    def get_stream_url(self) -> str:
        return f"http://{get_local_ip()}:{self.port}/stream.mp3"

    def start(self) -> None:
        if self._server is not None:
            return

        broadcaster = self.broadcaster
        url         = self.get_stream_url()

        class _Handler(_AudioHandler):
            pass

        _Handler.broadcaster = broadcaster
        _Handler.stream_url  = url

        self._server = socketserver.ThreadingTCPServer(("0.0.0.0", self.port), _Handler)
        self._server.allow_reuse_address = True
        self._server.daemon_threads      = True

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
            name="StreamServer",
        )
        self._thread.start()
        logger.info("Stream server listening on :%d  →  %s", self.port, url)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server = None
