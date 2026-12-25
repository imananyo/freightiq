"""Record a scripted walkthrough of the running FreightIQ web app.

Needs: the app on http://localhost:8600 and headless Chrome listening on --remote-debugging-port=9333.
Writes JPEG frames plus their capture timestamps to OUT/frames/ and OUT/frames.json;
`make_video.py` turns them into a constant-frame-rate MP4.

    python video/record.py video/out
"""
import asyncio
import base64
import json
import math
import os
import random
import sys
import time
import urllib.request
from pathlib import Path

import websockets

APP = "http://localhost:8600"
W, H = 1920, 1080
HERE = Path(__file__).resolve().parent
# Record in slow motion: everything we control (pointer, scrolling, typing, pauses) and every CSS animation
# runs SLOW times slower, and make_video.py speeds it back up. Chrome's screencast tops out near 19 fps,
# so this gives ~38 captured frames per second of final video.
SLOW = float(os.environ.get("FIQ_SLOW", 2.0))


T0 = time.time()


def log(msg):
    print(f"[{time.time() - T0:6.1f}s] {msg}", flush=True)


async def sleep(seconds):
    await asyncio.sleep(seconds * SLOW)


class Recorder:
    def __init__(self, ws, out: Path):
        self.ws, self.out, self.n = ws, out, 0
        self.pending: dict[int, asyncio.Future] = {}
        self.frames: list[tuple[float, str]] = []
        self.errors: list[str] = []
        self.mouse = (W * 0.62, H * 0.55)
        (out / "frames").mkdir(parents=True, exist_ok=True)

    async def pump(self):
        try:
            await self._pump()
        except Exception as e:  # surface it: a dead pump would hang every call
            log(f"PUMP DIED: {e!r}")
            raise

    async def _pump(self):
        async for raw in self.ws:
            m = json.loads(raw)
            if "id" in m and m["id"] in self.pending:
                self.pending.pop(m["id"]).set_result(m)
            elif m.get("method") == "Page.screencastFrame":
                p = m["params"]
                name = f"{len(self.frames):06d}.jpg"
                (self.out / "frames" / name).write_bytes(base64.b64decode(p["data"]))
                self.frames.append((p["metadata"]["timestamp"], name))
                asyncio.ensure_future(self.call("Page.screencastFrameAck", {"sessionId": p["sessionId"]}))
            elif m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.errors.append(d.get("exception", {}).get("description", d.get("text", "")))

    async def call(self, method, params=None):
        self.n += 1
        fut = asyncio.get_event_loop().create_future()
        self.pending[self.n] = fut
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
        try:
            m = await asyncio.wait_for(fut, 45)
        except asyncio.TimeoutError:
            raise RuntimeError(f"no reply to {method} {json.dumps(params)[:120]}") from None
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error']}")
        return m.get("result", {})

    async def js(self, expr, await_promise=True):
        r = await self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": await_promise, "returnByValue": True})
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS error in {expr[:80]}: {r['exceptionDetails'].get('exception', {}).get('description')}")
        return r.get("result", {}).get("value")

    # ---------------------------------------------------------------- input
    async def move(self, x, y, dur=0.9):
        x0, y0 = self.mouse
        # a slight arc looks more like a hand than a straight line
        bend = random.uniform(-0.12, 0.12) * math.hypot(x - x0, y - y0)
        t_start, total = time.perf_counter(), dur * SLOW
        while True:
            t = min(1.0, (time.perf_counter() - t_start) / total)   # time-based, so slow round trips don't stretch it
            e = t * t * (3 - 2 * t)
            px = x0 + (x - x0) * e - (y - y0) / (math.hypot(x - x0, y - y0) or 1) * bend * math.sin(math.pi * t)
            py = y0 + (y - y0) * e + (x - x0) / (math.hypot(x - x0, y - y0) or 1) * bend * math.sin(math.pi * t)
            await self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": px, "y": py})
            if t >= 1:
                break
            await asyncio.sleep(1 / 120)
        self.mouse = (x, y)

    async def to(self, sel, dur=0.9, dx=0.0, dy=0.0):
        r = await self.js(f"__D.rect({json.dumps(sel)})")
        if not r:
            raise RuntimeError(f"element not found: {sel}")
        await asyncio.sleep(0.05)
        r = await self.js(f"__D.rect({json.dumps(sel)})")
        await self.move(r["x"] + dx * r["w"], r["y"] + dy * r["h"], dur)
        return r

    async def click(self, sel, dur=0.9, pause=0.25):
        log(f"   click {sel}")
        await self.to(sel, dur)
        await sleep(pause)
        x, y = self.mouse
        for t in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1})
            await sleep(0.09)

    async def sweep(self, sel, dur=3.0, y=0.45, x0=0.08, x1=0.92):
        """Glide the pointer across a chart so its hover tooltips show."""
        log(f"   sweep {sel}")
        r = await self.to(sel, 0.8, dx=x0 - 0.5, dy=y - 0.5)
        await self.move(r["l"] + r["w"] * x1, r["t"] + r["h"] * y, dur)

    async def type(self, text, cps=16):
        for ch in text:
            await self.call("Input.insertText", {"text": ch})
            await sleep(random.uniform(0.6, 1.4) / cps)

    async def enter(self):
        for t in ("keyDown", "keyUp"):
            await self.call("Input.dispatchKeyEvent", {"type": t, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})

    # ---------------------------------------------------------------- flow
    async def wait_for(self, sel, timeout=30):
        end = time.time() + timeout * SLOW
        while time.time() < end:
            if await self.js(f"__D.ready({json.dumps(sel)})"):
                return True
            await asyncio.sleep(0.25)
        log(f"! timed out waiting for {sel}")
        return False

    async def page(self, pid, ready, n, title, sub, pos="left"):
        await self.js("__D.hideCaption()")
        await self.click(f'.nav a[href="#/{pid}"]', dur=0.8)
        await self.wait_for(ready)
        await sleep(0.6)
        await self.js(f"__D.caption({json.dumps(n)}, {json.dumps(title)}, {json.dumps(sub)}, {json.dumps(pos)})")
        log(f"{n} {pid}")

    async def scroll(self, target, ms=1600):
        log(f"   scroll {target}")
        await self.js(f"__D.scroll({json.dumps(target)}, {ms * SLOW})")


async def scenes(r: Recorder):
    s = sleep
    await r.js("__D.title()")
    await s(6.5)
    await r.js("__D.hideCard()")
    await s(0.8)

    await r.page("overview", "#c-ontime .main-svg", "01", "Network health at a glance",
                 "60,000 shipments over two years: on-time rate, tonnage, delay and freight cost, month on month")
    await s(2.0)
    await r.sweep("#c-ontime", 3.2)
    await s(0.6)
    await r.scroll("#c-weekly", 1800)
    await s(2.6)

    await r.page("map", "#map canvas", "02", "The freight network, live",
                 "53 stations and 131 segments, coloured by delay rate and sized by tonnage")
    await s(2.2)
    await r.click('#metric button[data-k="avg_congestion"]')
    await s(2.0)
    await r.click('#metric button[data-k="tons"]')
    await s(2.0)
    await r.scroll("#t-seg", 1700)
    await r.to("#t-seg tbody tr:nth-child(2)", 0.8)
    await s(2.0)

    await r.page("allocation", "#solve", "03", "Rake allocation, solved to optimality",
                 "A mixed-integer program assigns rakes to customer orders, pricing in ML-predicted delay and failure risk")
    await s(1.8)
    await r.click("#solve")
    await r.wait_for("#t-plan table", 60)
    await s(2.2)
    await r.scroll("#c-cost", 1700)
    await r.sweep("#c-cost", 2.4, y=0.55)
    await s(1.2)
    await r.scroll("#t-plan", 1700)
    await s(2.4)

    await r.page("routes", "#go", "04", "Risk-aware routing",
                 "The fastest timetable route vs the route with the lowest predicted ETA once expected delay is costed in")
    await s(1.6)
    await r.click("#go")
    await r.wait_for("#rout .kpi, #rout table", 40)
    await s(2.4)
    await r.scroll("#rout", 1700)
    await s(3.2)

    await r.page("delay", "#go", "05", "Delay and ETA prediction",
                 "Gradient-boosted models (AUC 0.76) plus a Monte Carlo estimate of the chance of arriving late")
    await s(1.4)
    await r.click("#go")
    await r.wait_for("#out .kpi", 40)
    await s(2.6)
    await r.scroll("#c-legs", 1700)
    await r.sweep("#c-legs", 2.6, y=0.5, x0=0.15, x1=0.85)
    await s(1.4)

    await r.page("forecast", "#c-fc .main-svg", "06", "Demand forecasting with honest backtests",
                 "Walk-forward backtests pick the best of seasonal-naive, SARIMAX and LightGBM (9.4% error), with 80% intervals")
    await s(2.0)
    await r.sweep("#c-fc", 3.4, y=0.5, x0=0.55, x1=0.97)
    await s(0.8)
    await r.scroll("#c-bt", 1700)
    await s(2.4)

    await r.page("resilience", "#wmap canvas", "07", "What if a junction closes?",
                 "Network centrality finds the fragile stations; closing one reroutes the 300 largest flows and measures the cost")
    await r.wait_for("#out .kpi, #out table", 40)
    await s(3.0)
    await r.scroll("#out", 1700)
    await s(3.0)

    await r.page("assets", "#c-h .main-svg, #t-r table", "08", "Predictive maintenance",
                 "A Random Forest ranks every rake by its 30-day failure risk; the allocation optimiser avoids the risky ones")
    await s(2.2)
    await r.scroll("#t-r", 1700)
    await s(2.6)

    await r.page("copilot", "#q", "09", "Ask it in plain English",
                 "An offline ML intent router calls the same models and solvers, and understands follow-up questions", "right")
    await s(1.4)
    await r.click("#q", pause=0.3)
    await r.type("Will a coal rake from Dhanbad to Nhava Sheva tomorrow be late?")
    await s(0.4)
    await r.enter()
    await r.wait_for("#msgs .tools", 30)
    await s(3.4)
    await r.type("and for cement?")
    await s(0.3)
    await r.enter()
    await s(3.4)
    await r.type("which stations are the worst bottlenecks")
    await s(0.3)
    await r.enter()
    await s(4.0)

    await r.page("evaluation", "#c-opt .main-svg", "10", "Measured, not claimed",
                 "Optimality gaps, model metrics against baselines, and copilot accuracy on questions it never saw in training")
    await s(2.6)
    await r.scroll("#t-ml", 2000)
    await s(2.4)
    await r.scroll("#c-rt", 1800)
    await s(2.8)

    await r.js("__D.hideCaption()")
    await r.move(W * 0.97, H * 0.96, 0.8)
    await r.js("""__D.end([["0.0%", "optimality gap: CBC and CP-SAT prove the optimal plan"],
                          ["6–19%", "higher expected cost when plans ignore ML delay predictions"],
                          ["86%", "copilot accuracy on unseen questions, vs 37% for keyword rules"]])""")
    await s(7.5)


async def main(out):
    out = Path(out)
    tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
    ws_url = [t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"]
    async with websockets.connect(ws_url, max_size=100_000_000) as ws:
        r = Recorder(ws, out)
        pump = asyncio.ensure_future(r.pump())
        await r.call("Runtime.enable")
        await r.call("Page.enable")
        await r.call("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": 1, "mobile": False})
        await r.call("Page.navigate", {"url": f"{APP}/#/overview"})
        await asyncio.sleep(2)
        await r.js("localStorage.clear()")
        await r.call("Page.navigate", {"url": f"{APP}/?rec=1#/overview"})
        await asyncio.sleep(3)
        await r.js(f"window.__SLOW = {SLOW};" + (HERE / "director.js").read_text(encoding="utf-8"))
        await r.call("Animation.enable")
        await r.call("Animation.setPlaybackRate", {"playbackRate": 1 / SLOW})
        await r.js("document.querySelector('.content').scrollTop = 0")
        # title card first, then start capturing so the video opens on it
        await r.js("__D.blank()")
        await r.call("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": W, "maxHeight": H, "everyNthFrame": 1})
        await asyncio.sleep(0.6)
        t0 = time.time()
        try:
            await scenes(r)
        finally:
            await r.call("Page.stopScreencast")
            await asyncio.sleep(0.3)
            pump.cancel()
        (out / "frames.json").write_text(json.dumps({"slow": SLOW, "frames": r.frames}))
        span = r.frames[-1][0] - r.frames[0][0] if r.frames else 0
        print(f"{len(r.frames)} frames over {span:.1f} s ({len(r.frames) / max(span, 1):.1f} fps), wall {time.time() - t0:.1f} s")
        if r.errors:
            print("page errors:", r.errors[:5])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else str(HERE / "out")))
