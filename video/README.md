# Demo video

A scripted, captioned 1080p walkthrough of the web app, recorded from the real running app (no mock-ups).

```powershell
# 1. app running on :8600
.\scripts\run.ps1
# 2. headless Chrome on the GPU, DevTools on port 9333
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --headless=new --use-angle=d3d11 --enable-gpu `
  --ignore-gpu-blocklist --hide-scrollbars --window-size=1920,1080 --remote-debugging-port=9333 `
  --user-data-dir="$env:TEMP\fiq-rec" about:blank
# 3. record (about 5.5 min, slow motion) and edit (about 1 min)
.\.venv\Scripts\python.exe video\record.py video\out
.\.venv\Scripts\python.exe video\make_video.py video\out
```

Output in `video/out/` (git-ignored): `freightiq-demo.mp4` (H.264 + AAC), `freightiq-demo-silent.mp4`, `thumbnail.jpg`.

- `record.py` drives real mouse, keyboard and scroll input through the Chrome DevTools Protocol, so hovers,
  tooltips and solver runs are genuine, and captures frames with Page.startScreencast. The scene list is the
  `scenes()` function: edit captions, order and timing there.
- Chrome's screencast tops out near 20 fps, so the recording runs `FIQ_SLOW` (default 2) times slower:
  the pointer, scrolling, typing, pauses and CSS animations (DevTools `Animation.setPlaybackRate`) are all
  stretched, and `make_video.py` plays it back at normal speed as constant 30 fps.
- `director.js` is injected only while recording: visible cursor, click ripples, chapter captions and the
  title / end cards (the title card draws the real network from `/api/stations` and `/api/segments`).
- `music.py` synthesises an original ambient bed with numpy, so the audio has no licensing restrictions.
  Swap in your own track by replacing `music.wav` before the final mux step if you prefer.
