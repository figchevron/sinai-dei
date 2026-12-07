import hashlib
import hmac
import http.server
import json
import os
import socketserver
import struct
import subprocess
import time
import webbrowser

PORT = 8765
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WATCH_SCRIPT = os.path.join(BASE_DIR, "watch-and-install.ps1")
SUMMARY_FILE = os.path.join(BASE_DIR, "logs", "summary.csv")

SECRET = b"F1G_S3CuR3_K3y_2026!"
STEP_SECONDS = 600
NORMAL_DIGITS = 6
MASTER_DIGITS = 10

watcher_proc = None


def generate_totp(digits: int, now: float | None = None) -> tuple[str, int]:
    if now is None:
        now = time.time()
    counter = int(now // STEP_SECONDS)
    remaining = STEP_SECONDS - int(now % STEP_SECONDS)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(SECRET, msg, hashlib.sha256).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    code = str(code_int % (10**digits)).zfill(digits)
    return code, remaining


HTML_PAGE = """<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>FIG-H52 Control &amp; TOTP</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #22c55e;
      --red: #ef4444;
      --border: #334155;
    }
    * { box-sizing: border-box; font-family: system-ui, -apple-system, Segoe UI, sans-serif; }
    body {
      margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
      display: flex; align-items: center; justify-content: center; padding: 24px;
    }
    .container {
      width: 100%; max-width: 520px; background: var(--card);
      border: 1px solid var(--border); border-radius: 16px; padding: 28px;
      box-shadow: 0 20px 50px rgba(0,0,0,0.4);
    }
    h1 { margin: 0 0 6px; font-size: 22px; }
    .sub { color: var(--muted); font-size: 14px; margin-bottom: 24px; }
    .totp-box {
      background: #0b1220; border: 1px solid var(--border); border-radius: 12px;
      padding: 18px; margin-bottom: 16px; text-align: center;
    }
    .label { font-size: 13px; color: var(--muted); margin-bottom: 6px; }
    .code {
      font-size: 36px; font-weight: 700; letter-spacing: 6px;
      font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
      color: var(--accent); direction: ltr;
    }
    .timer { font-size: 13px; color: var(--muted); margin-top: 8px; }
    .controls { display: flex; gap: 12px; margin-top: 22px; }
    button {
      flex: 1; padding: 14px 18px; border: none; border-radius: 10px;
      font-size: 16px; font-weight: 600; cursor: pointer; transition: opacity 0.15s;
    }
    button:hover { opacity: 0.9; }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-start { background: var(--green); color: #052e16; }
    .btn-stop { background: var(--red); color: #fff; }
    .status {
      margin-top: 16px; padding: 12px; border-radius: 10px;
      background: #0b1220; border: 1px solid var(--border);
      font-size: 14px; display: flex; justify-content: space-between; align-items: center;
    }
    .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-left: 8px; }
    .dot.on { background: var(--green); box-shadow: 0 0 8px var(--green); }
    .dot.off { background: var(--muted); }
  </style>
</head>
<body>
  <div class="container">
    <h1>לוח בקרה FIG-H52</h1>
    <div class="sub">קוד TOTP (מתוך Hebron) + הפעלת סקריפט התקנה אוטומטי</div>

    <div class="totp-box">
      <div class="label" style="color: #fbbf24; font-weight: 600; margin-bottom: 10px;">קוד איפוס בחייגן: <span dir="ltr">*#*#7267#*#*</span></div>
      <div class="label">קוד רגיל (6 ספרות)</div>
      <div class="code" id="normalCode">------</div>
      <div class="label" style="margin-top: 14px;">קוד מאסטר (10 ספרות)</div>
      <div class="code" id="masterCode" style="font-size: 28px;">----------</div>
      <div class="timer" id="timer">מתעדכן בעוד -- שניות</div>
    </div>

    <div class="totp-box" style="text-align: right; font-size: 14px; line-height: 1.7;">
      <div class="label" style="color: var(--text); font-weight: 700; margin-bottom: 6px;">הוראות עבודה:</div>
      <div>1. הזינו בחייגן <b dir="ltr">*#*#7267#*#*</b> והשתמשו בקוד ה-TOTP למעלה לאיפוס.</div>
      <div>2. לאחר האיפוס: הפעילו <b>ניפוי באגים ב-USB</b> (אפשרויות מפתח) ואשרו את החיבור במכשיר.</div>
      <div>3. לחצו על <b>הפעל סקריפט</b> למטה וחברו את המכשירים (FIG-H52) למחשב.</div>
    </div>

    <div class="totp-box" style="text-align: right; font-size: 14px;">
      <div class="label" style="color: var(--text); font-weight: 700; margin-bottom: 8px;">בחר גרסת מתקין:</div>
      <label style="display:block; margin-bottom: 6px; cursor: pointer;">
        <input type="radio" name="apkChoice" value="flash-installer.apk" checked />
        <b>רגיל</b> (<code>flash-installer.apk</code>) — למכשירים מעודכנים
      </label>
      <label style="display:block; cursor: pointer;">
        <input type="radio" name="apkChoice" value="fig-yanes-installer.apk" />
        <b>חלופי</b> (<code>fig-yanes-installer.apk</code> 0.13.0) — למכשירים לא מעודכנים (עם פיג סרוויס המקורי)
      </label>
    </div>

    <div class="status">
      <div><span class="dot off" id="statusDot"></span><span id="statusText">הסקריפט כבוי</span></div>
      <div style="color: var(--muted); font-size: 12px;" id="pidText"></div>
    </div>

    <div class="controls">
      <button class="btn-start" id="startBtn" onclick="startScript()">הפעל סקריפט</button>
      <button class="btn-stop" id="stopBtn" onclick="stopScript()" disabled>עצור סקריפט</button>
    </div>

    <div class="totp-box" style="margin-top: 18px; text-align: right;">
      <div class="label" style="color: var(--text); font-weight: 700; margin-bottom: 8px;">סטטוס מכשירים אחרונים:</div>
      <div id="devicesList" style="font-size: 13px; color: var(--muted); max-height: 180px; overflow-y: auto;">אין עדיין מכשירים</div>
    </div>
  </div>

  <script>
    async function refresh() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        document.getElementById('normalCode').textContent = data.normal;
        document.getElementById('masterCode').textContent = data.master;
        document.getElementById('timer').textContent = `תוקף הקוד: ${data.remaining} שניות`;

        const dot = document.getElementById('statusDot');
        const txt = document.getElementById('statusText');
        const pid = document.getElementById('pidText');
        const startBtn = document.getElementById('startBtn');
        const stopBtn = document.getElementById('stopBtn');

        if (data.running) {
          dot.className = 'dot on';
          txt.textContent = 'הסקריפט רץ ומאזין למכשירי FIG-H52';
          pid.textContent = `PID: ${data.pid}`;
          startBtn.disabled = true;
          stopBtn.disabled = false;
        } else {
          dot.className = 'dot off';
          txt.textContent = 'הסקריפט כבוי';
          pid.textContent = '';
          startBtn.disabled = false;
          stopBtn.disabled = true;
        }

        const listEl = document.getElementById('devicesList');
        if (data.devices && data.devices.length > 0) {
          listEl.innerHTML = data.devices.slice(-20).reverse().map(d => {
            const color = d.status === 'SUCCESS' ? '#22c55e' : (d.status === 'FAILED' ? '#ef4444' : '#94a3b8');
            return `<div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid #1e293b;">
              <span dir="ltr">${d.serial} (${d.model})</span>
              <span style="color:${color};font-weight:600;">${d.status}</span>
            </div>`;
          }).join('');
        } else {
          listEl.textContent = 'אין עדיין מכשירים';
        }
      } catch (e) {}
    }

    async function startScript() {
      const apk = document.querySelector('input[name="apkChoice"]:checked').value;
      await fetch('/api/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ apk })
      });
      refresh();
    }

    async function stopScript() {
      await fetch('/api/stop', { method: 'POST' });
      refresh();
    }

    refresh();
    setInterval(refresh, 1000);
  </script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global watcher_proc
        if self.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/status":
            running = watcher_proc is not None and watcher_proc.poll() is None
            normal, remaining = generate_totp(NORMAL_DIGITS)
            master, _ = generate_totp(MASTER_DIGITS)
            devices = []
            if os.path.exists(SUMMARY_FILE):
                try:
                    with open(SUMMARY_FILE, "r", encoding="utf-8-sig") as f:
                        lines = f.read().splitlines()
                    for line in lines[1:]:
                        parts = line.split(",")
                        if len(parts) >= 4:
                            devices.append({
                                "ts": parts[0],
                                "serial": parts[1],
                                "model": parts[2],
                                "status": parts[3],
                            })
                except Exception:
                    pass
            self._send_json(
                {
                    "normal": normal,
                    "master": master,
                    "remaining": remaining,
                    "running": running,
                    "pid": watcher_proc.pid if running else None,
                    "devices": devices,
                }
            )
        else:
            self.send_error(404)

    def do_POST(self):
        global watcher_proc
        if self.path == "/api/start":
            length = int(self.headers.get("Content-Length", 0))
            apk_name = "flash-installer.apk"
            if length > 0:
                try:
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    if payload.get("apk") in ("flash-installer.apk", "fig-yanes-installer.apk"):
                        apk_name = payload["apk"]
                except Exception:
                    pass
            if watcher_proc is None or watcher_proc.poll() is not None:
                watcher_proc = subprocess.Popen(
                    [
                        "powershell",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        WATCH_SCRIPT,
                        "-ApkName",
                        apk_name,
                    ],
                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                )
            self._send_json({"ok": True, "pid": watcher_proc.pid, "apk": apk_name})
        elif self.path == "/api/stop":
            if watcher_proc is not None and watcher_proc.poll() is None:
                watcher_proc.terminate()
                watcher_proc = None
            self._send_json({"ok": True})
        else:
            self.send_error(404)


if __name__ == "__main__":
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("127.0.0.1", PORT), Handler) as httpd:
        url = f"http://127.0.0.1:{PORT}/"
        print(f"Dashboard running at {url}")
        webbrowser.open(url)
        httpd.serve_forever()
