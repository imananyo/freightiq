"""Turn the recorded frames into the final portfolio video.

    python video/make_video.py video/out

Produces in OUT/:
  freightiq-demo.mp4         1920x1080, 30 fps, H.264 + AAC music (web/YouTube/LinkedIn ready)
  freightiq-demo-silent.mp4  the same without audio
  thumbnail.jpg              1280x720 cover frame from the title card
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS = 30


def ffmpeg(*args):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("ffmpeg not found on PATH")
    subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def main(out):
    out = Path(out)
    meta = json.loads((out / "frames.json").read_text())
    slow, frames = meta["slow"], meta["frames"]
    t0 = frames[0][0]
    times = [(t - t0) / slow for t, _ in frames]
    total = times[-1] + 0.5

    # Resample to a constant frame rate: each output frame shows the latest captured frame at that instant.
    lines, j = [], 0
    picks = []
    for k in range(int(total * FPS)):
        at = k / FPS
        while j + 1 < len(times) and times[j + 1] <= at:
            j += 1
        picks.append(frames[j][1])
    # collapse runs of the same frame into one concat entry
    run_name, run_len = picks[0], 0
    for name in picks + [None]:
        if name == run_name:
            run_len += 1
            continue
        lines.append(f"file 'frames/{run_name}'\nduration {run_len / FPS:.6f}")
        run_name, run_len = name, 1
    lines.append(f"file 'frames/{picks[-1]}'")
    (out / "concat.txt").write_text("\n".join(lines) + "\n")
    seconds = len(picks) / FPS
    print(f"{len(frames)} captured frames -> {len(picks)} output frames, {seconds:.1f} s "
          f"({len(frames) / (times[-1] or 1):.1f} captured fps of final video)")

    silent = out / "freightiq-demo-silent.mp4"
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(out / "concat.txt"),
           "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
           "-profile:v", "high", "-tune", "animation", "-r", str(FPS), "-movflags", "+faststart", str(silent))

    music = out / "music.wav"
    subprocess.run([sys.executable, str(HERE / "music.py"), str(music), f"{seconds:.2f}"], check=True)
    ffmpeg("-i", str(silent), "-i", str(music), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-af", "loudnorm=I=-19:TP=-2:LRA=9", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
           "-shortest", "-movflags", "+faststart", str(out / "freightiq-demo.mp4"))

    ffmpeg("-ss", "5.2", "-i", str(silent), "-frames:v", "1", "-vf", "scale=1280:720", "-q:v", "2", str(out / "thumbnail.jpg"))
    for f in ("freightiq-demo.mp4", "freightiq-demo-silent.mp4", "thumbnail.jpg"):
        print(f"  {out / f}  {(out / f).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(HERE / "out"))
