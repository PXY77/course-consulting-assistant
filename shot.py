# -*- coding: utf-8 -*-
"""用 Chrome(CDP) 打开真实前端，按脚本发消息并截图，供集成测试报告使用。"""

import base64
import json
import os
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9333
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "shots")
PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_chrome_profile")

STEPS = [
    ("01_记忆写入", "我叫小林，我在成都做运营，想转做 AI 应用开发"),
    ("02_多步任务规划", "先说说 RAG 的切片怎么定，再帮我看下今天的成都天气"),
    ("03_意图引导反问", "帮我查一下"),
    ("04_后续问题推荐", "主流 Agent 开发框架怎么对比"),
]


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=300)
        self.mid = 0

    def send(self, method, **params):
        self.mid += 1
        self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.mid:
                return msg

    def js(self, expr, await_promise=False, timeout=90):
        r = self.send("Runtime.evaluate", expression=expr, awaitPromise=await_promise,
                      returnByValue=True, timeout=timeout * 1000)
        return (r.get("result") or {}).get("result", {}).get("value")

    def wait_js(self, expr, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expr):
                return True
            time.sleep(1)
        return False

    def shot(self, path, full=True):
        if full:
            m = self.send("Page.getLayoutMetrics")["result"]
            h = int(m["cssContentSize"]["height"])
            self.send("Emulation.setDeviceMetricsOverride", width=1440, height=max(900, min(h, 2400)),
                      deviceScaleFactor=2, mobile=False)
            time.sleep(0.6)
        r = self.send("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["result"]["data"]))
        return path


def main():
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(PROFILE):
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", PROFILE], capture_output=True)
    proc = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
        "--no-first-run", "--no-default-browser-check", "--window-size=1440,1000",
        "--hide-scrollbars", "--force-device-scale-factor=2", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json").read().decode())
    page = [t for t in targets if t["type"] == "page"][0]
    cdp = CDP(page["webSocketDebuggerUrl"])
    cdp.send("Page.enable")
    cdp.send("Runtime.enable")

    cdp.send("Page.navigate", url="http://127.0.0.1:8848/api/demo-login?user=demo_p4")
    time.sleep(2)
    cdp.send("Emulation.setDeviceMetricsOverride", width=1440, height=1000, deviceScaleFactor=2, mobile=False)
    cdp.wait_js("!!document.getElementById('send-btn') && !document.getElementById('app-view').classList.contains('hidden')", 60)

    for name, text in STEPS:
        n0 = cdp.js("document.querySelectorAll('.msg.assistant').length") or 0
        cdp.js(f"(()=>{{const i=document.getElementById('msg-input');i.value={json.dumps(text)};}})()")
        cdp.js("document.getElementById('send-btn').click()")
        end = time.time() + 150
        while time.time() < end:
            time.sleep(1.5)
            busy = cdp.js("state.busy")
            n = cdp.js("document.querySelectorAll('.msg.assistant').length") or 0
            if not busy and n > n0:
                break
        time.sleep(3)
        path = os.path.join(OUT, name + ".png")
        cdp.shot(path)
        print("saved", path)

    proc.terminate()
    print("done")


if __name__ == "__main__":
    main()

