"""Diagnostics – run once then delete."""
import time, soco, requests

URL = "http://192.168.1.18:5000/stream.mp3"

print("=== Health ===")
r = requests.get("http://192.168.1.18:5000/health", timeout=3)
print(r.json())

print("\n=== MP3 stream first 512 bytes ===")
r = requests.get(URL, stream=True, timeout=5)
chunk = next(r.iter_content(512))
r.close()
print("Content-Type:", r.headers.get("Content-Type"))
print("Starts with:", chunk[:4].hex(), "  (ff fb or ff f3 = valid MP3 sync word)")

print("\n=== Manually play on Sonos ===")
devs = list(soco.discover(timeout=5) or [])
d = devs[0]
print(f"{d.player_name}  vol={d.volume}")
if d.volume < 35:
    d.volume = 40
    print("Raised volume to 40")

d.play_uri(URL, title="SonosStream MP3 Test")
for i in range(8):
    time.sleep(1)
    state = d.get_current_transport_info().get("current_transport_state")
    print(f"  t+{i+1}s  state={state}")
    if state == "PLAYING":
        print("\nSUCCESS! Sonos is PLAYING.")
        break
else:
    print("\nFAILED: never reached PLAYING state")
