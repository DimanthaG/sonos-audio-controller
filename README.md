# SonosStream

Stream your Windows PC's audio output to any Sonos speaker on the same network — all from a minimal system-tray widget.

---

## How it works

```
Windows audio output (WASAPI loopback)
        │
        ▼
AudioCaptureThread (QThread)
        │  raw 16-bit PCM chunks
        ▼
StreamServer (Flask, port 5000)
        │  http://<LAN_IP>:5000/stream.wav
        ▼
Sonos speaker  ←  play_uri() via SoCo
```

1. **AudioCaptureThread** captures whatever is playing on your default Windows output using `soundcard`'s WASAPI loopback interface.
2. **StreamServer** serves those chunks as a live-streaming WAV over HTTP.
3. **SoCo** tells the chosen Sonos speaker to `play_uri()` pointing at that URL.
4. The **system-tray widget** gives you play/pause, volume control, and speaker selection.

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | [python.org](https://www.python.org/downloads/) |
| Windows 10/11 | WASAPI loopback is Windows-only |
| Sonos speaker | Must be on the same LAN/subnet as the PC |
| `soundcard` native libs | Installed automatically via pip; requires WASAPI |

---

## Installation

```powershell
# 1. Clone / download this folder, then:
cd h:\Sonos

# 2. Create a virtual environment (recommended)
python -m venv .venv
.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt
```

---

## Running

```powershell
# With console (good for first-run debugging)
python main.py

# Without console window (daily use)
pythonw main.py
```

A broadcast-tower icon appears in the system tray.  
**Left-click** the icon to open/close the control widget.  
**Right-click** for context menu (startup toggle, quit).

---

## Usage

| Control | Action |
|---|---|
| Speaker dropdown | Select the target Sonos speaker |
| ⟳ button | Re-scan the network for Sonos speakers |
| Volume slider | Set speaker volume (0–100) |
| ▶ / ⏸ button | Start / stop streaming |
| ✕ button | Hide the widget (still running in tray) |

### Run at startup

Right-click the tray icon → **Run at Startup**.  
This writes an entry to `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` using `pythonw.exe` so no console window appears.

---

## Building a standalone executable

```powershell
pip install pyinstaller
pyinstaller --noconsole --onefile --name SonosStream main.py
# Output: dist\SonosStream.exe
```

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| "soundcard is not installed" | `pip install soundcard` |
| "Cannot open loopback device" | Ensure the default playback device is active; try running as admin |
| "No Sonos speakers found" | Confirm PC and Sonos are on the same subnet; check firewall |
| Sonos plays silence | Make sure something is playing on the PC before pressing ▶ |
| High latency | Reduce `CHUNK_FRAMES` in `stream_server.py` (trade: higher CPU) |
| Port 5000 conflict | Change `port=5000` in `main.py`/`tray.py` to any free port |

---

## Architecture overview

```
main.py
└── SonosTrayApp (tray.py)
    ├── QSystemTrayIcon + context menu
    ├── SonosWidget (widget.py)          ← frameless popup
    ├── SonosController (sonos_manager.py)
    │   └── SonosDiscoveryThread
    ├── AudioCaptureThread (audio_capture.py)  ← QThread
    │       audio_chunk signal ──────────────────────────┐
    └── StreamServer (stream_server.py)                  │
            AudioBroadcaster  ◄────────────────────────┘
            Flask /stream.wav  → Sonos
```

---

## Dependencies

| Package | Purpose |
|---|---|
| `PyQt6` | GUI framework (tray, widget, threads) |
| `soco` | Sonos UPnP control |
| `soundcard` | WASAPI loopback audio capture |
| `flask` | Lightweight HTTP audio stream server |
| `numpy` | float32 → int16 PCM conversion |
| `qtawesome` | Font-Awesome icons for the UI |
| `lameenc` | Optional MP3 encoding (future use) |
