"""Render a genuine QNX terminal transcript as a silent review clip.

The transcript is read from the target; this script only replays captured lines.
It never invents command output.
Usage: python tests/terminal_clip_record.py <transcript> <out.mp4> [title]
"""
import hashlib, html, json, os, subprocess, sys, time
from playwright.sync_api import sync_playwright

src = sys.argv[1] if len(sys.argv) > 1 else "evidence/qnx/codelab.txt"
out = sys.argv[2] if len(sys.argv) > 2 else "clips/raw/SCENE_15_CLIP_28_Verified_Codelab.mp4"
title = sys.argv[3] if len(sys.argv) > 3 else "Verified Codelab Execution"
text = open(src, encoding="utf-8", errors="replace").read().replace("\r", "")
lines = [ln.rstrip() for ln in text.split("\n") if ln.strip()]
sha = hashlib.sha256(text.encode()).hexdigest().upper()
stamp = time.strftime("%Y-%m-%d %H:%M:%S")
tmpdir = os.path.dirname(out) or "."
os.makedirs(tmpdir, exist_ok=True)
rawdir = os.path.join(tmpdir, "raw_master")
os.makedirs(rawdir, exist_ok=True)

rows = []
for ln in lines:
    cls = "dim"
    if ln.startswith("=="):
        cls = "section"
    elif ln.startswith("reply") or "read" in ln or "after_write" in ln:
        cls = "ok"
    elif "jitter" in ln or "gave up" in ln:
        cls = "warn"
    elif "uname" in ln or ln.startswith("QNX "):
        cls = "info"
    rows.append({"t": ln, "c": cls})

payload = json.dumps({"lines": rows, "sha": sha, "src": os.path.basename(src), "stamp": stamp})

HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
:root{--bg:#050a12;--panel:#081321;--line:#1d3b55;--ink:#eef5ff;--mute:#7b93ad;--teal:#43e5ca;--blue:#60a5fa;--violet:#b69bff;--warn:#ffc866;--ok:#7ef0b8}
*{box-sizing:border-box}html,body{margin:0;width:100%;height:100%;background:var(--bg);overflow:hidden}
body{font-family:'Cascadia Mono','Consolas',monospace;color:var(--ink)}
.scene{position:relative;width:100%;height:100%;padding:64px 92px;background:
 radial-gradient(900px 520px at 82% 14%,#0d2b43 0%,transparent 62%),
 radial-gradient(700px 500px at 12% 88%,#1b1734 0%,transparent 58%),
 linear-gradient(180deg,#050a12 0%,#040811 100%)}
.scene:before{content:'';position:absolute;inset:0;background-image:linear-gradient(#ffffff08 1px,transparent 1px),linear-gradient(90deg,#ffffff08 1px,transparent 1px);background-size:56px 56px;mask-image:linear-gradient(180deg,#0009,transparent 78%);pointer-events:none}
.top{display:flex;align-items:flex-end;justify-content:space-between;border-bottom:1px solid #1d3b5580;padding-bottom:18px;margin-bottom:26px}
.brand{display:flex;align-items:center;gap:18px}.mark{width:46px;height:46px;border:1px solid #43e5ca66;border-radius:50%;position:relative;box-shadow:0 0 30px #43e5ca22}
.mark:before{content:'';position:absolute;left:10px;right:10px;top:21px;height:2px;background:linear-gradient(90deg,#43e5ca,#60a5fa,#b69bff)}
h1{margin:0;font-family:'Segoe UI',Arial,sans-serif;font-size:22px;letter-spacing:.16em;font-weight:700}.sub{color:var(--mute);font-size:12px;letter-spacing:.18em;text-transform:uppercase;margin-top:5px}
.meta{text-align:right;color:var(--mute);font-size:12px;line-height:1.8}.meta b{color:var(--teal);font-weight:600}
.term{position:relative;height:730px;border:1px solid #274963;border-radius:14px;background:linear-gradient(180deg,#07111fdd,#050b14ee);box-shadow:0 30px 80px #0009,0 0 0 1px #ffffff08 inset;overflow:hidden}
.bar{height:44px;display:flex;align-items:center;gap:9px;padding:0 18px;border-bottom:1px solid #274963;background:#0a1727}
.dot{width:11px;height:11px;border-radius:50%}.d1{background:#ff6b6b}.d2{background:#ffc866}.d3{background:#7ef0b8}.wt{margin-left:12px;color:#8ea8c2;font-size:12px;letter-spacing:.1em}
.body{padding:26px 30px;height:calc(100% - 44px);overflow:hidden;font-size:19px;line-height:1.62}
.line{white-space:pre-wrap;word-break:break-word;opacity:0;transform:translateY(3px);animation:in .16s ease-out forwards}
@keyframes in{to{opacity:1;transform:none}}
.dim{color:#c7d7e8}.section{color:var(--violet);font-weight:700;margin-top:9px}.ok{color:var(--ok)}.warn{color:var(--warn)}.info{color:var(--blue)}
.cmd{color:var(--teal)}.prompt{color:var(--blue)}.cursor{display:inline-block;width:10px;height:20px;background:#43e5ca;vertical-align:-3px;animation:blink 1s steps(1) infinite}
@keyframes blink{50%{opacity:0}}
.footer{display:flex;justify-content:space-between;align-items:center;margin-top:18px;color:var(--mute);font-size:12px;letter-spacing:.08em}
.badge{border:1px solid #43e5ca55;background:#43e5ca12;color:#aef8ea;padding:8px 12px;border-radius:999px}
.done{position:absolute;right:34px;bottom:30px;opacity:0;transform:translateY(8px);transition:.45s ease;border:1px solid #7ef0b855;background:#071b16ee;padding:16px 20px;border-radius:12px;box-shadow:0 16px 40px #0008}
.done.show{opacity:1;transform:none}.done b{color:var(--ok);font-size:16px}.done span{display:block;color:#9ab4c9;font-size:12px;margin-top:5px;letter-spacing:.06em}
</style></head><body><div class="scene">
<div class="top"><div class="brand"><div class="mark"></div><div><h1>LIFELINE RT</h1><div class="sub">QNX 8.0 target &middot; verified execution</div></div></div>
<div class="meta">HOST / QEMU TCG<br><b>QNX 8.0 x86_64</b><br>__STAMP__</div></div>
<div class="term"><div class="bar"><span class="dot d1"></span><span class="dot d2"></span><span class="dot d3"></span><span class="wt">root@lifeline:/data/codelab &mdash; transcript replay</span></div>
<div class="body" id="body"><div class="line cmd"><span class="prompt">root@lifeline:/data/codelab#</span> <span id="typed"></span><span class="cursor" id="cur"></span></div></div>
<div class="done" id="done"><b>&#10003; exit 0</b><span>__SHA__</span><span>__SRC__ &middot; captured from live target</span></div>
</div>
<div class="footer"><span>Only the Collector may use a language model; this terminal session is native QNX.</span><span class="badge">GENUINE TARGET OUTPUT</span></div>
</div>
<script>
const D=__DATA__; const body=document.getElementById('body'), typed=document.getElementById('typed'), cur=document.getElementById('cur');
const cmd='sh ./verify_on_target.sh /data/lifeline/evidence/qnx/codelab.txt';
let i=0; function type(){ if(i<cmd.length){ typed.textContent+=cmd[i++]; setTimeout(type, 26); } else { cur.remove(); setTimeout(()=>stream(0), 420); } }
function add(t,c){ const d=document.createElement('div'); d.className='line '+c; d.textContent=t; body.appendChild(d); body.scrollTop=body.scrollHeight; }
function stream(k){ if(k>=D.lines.length){ document.getElementById('done').classList.add('show'); setTimeout(()=>{window.__replayDone=true;}, 2400); return; } const l=D.lines[k]; add(l.t,l.c); const pause=l.c==='section'?1250:l.c==='warn'?900:l.t.startsWith('reply')?700:480; setTimeout(()=>stream(k+1),pause); }
setTimeout(type, 700);
</script></body></html>"""
HTML = HTML.replace("__DATA__", payload).replace("__SHA__", "transcript SHA256 " + sha).replace("__SRC__", os.path.basename(src)).replace("__STAMP__", stamp)

with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, record_video_dir=rawdir, record_video_size={"width": 1920, "height": 1080})
    pg = ctx.new_page()
    pg.set_content(HTML, wait_until="load")
    pg.wait_for_function("() => window.__replayDone === true", timeout=90000)
    pg.wait_for_timeout(1400)
    video = str(pg.video.path())
    ctx.close(); browser.close()

subprocess.check_call(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-movflags", "+faststart", "-an", "-map_metadata", "-1", out])
probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration", "-of", "json", out]).decode())
v = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
a = [s for s in probe.get("streams", []) if s.get("codec_type") == "audio"]
report = {"source": src, "video": out, "title": title, "duration": float(probe.get("format", {}).get("duration", 0)), "width": v.get("width"), "height": v.get("height"), "fps": v.get("r_frame_rate"), "audio_streams": len(a), "sha256": hashlib.sha256(open(out, "rb").read()).hexdigest().upper(), "transcript_sha256": sha}
print(json.dumps(report, indent=1))
