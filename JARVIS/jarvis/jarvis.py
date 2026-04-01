"""
J.A.R.V.I.S. - Just A Rather Very Intelligent System
Real PC monitoring + AI conversation + Iron Man HUD
Runs locally, reads your actual hardware stats.

Requirements:
    pip install psutil anthropic flask requests

Usage:
    python jarvis.py
    Then open http://localhost:5000 in your browser
"""

import json
import os
import platform
import socket
import subprocess
import threading
import time
from datetime import datetime

import psutil
import requests
from anthropic import Anthropic
from flask import Flask, Response, jsonify, render_template_string, request

app = Flask(__name__)
client = Anthropic()
chat_history = []
chat_lock = threading.Lock()

# ── real system data ──────────────────────────────────────────────────────────

def get_system_stats():
    cpu_percent = psutil.cpu_percent(interval=0.1)
    cpu_freq = psutil.cpu_freq()
    cpu_count = psutil.cpu_count(logical=False)
    cpu_threads = psutil.cpu_count(logical=True)

    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()

    disk_io = psutil.disk_io_counters()
    net_io = psutil.net_io_counters()

    disks = []
    for part in psutil.disk_partitions():
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append({
                "device": part.device,
                "mountpoint": part.mountpoint,
                "total_gb": round(usage.total / 1e9, 1),
                "used_gb": round(usage.used / 1e9, 1),
                "free_gb": round(usage.free / 1e9, 1),
                "percent": usage.percent,
            })
        except Exception:
            pass

    battery = None
    try:
        b = psutil.sensors_battery()
        if b:
            battery = {
                "percent": round(b.percent, 1),
                "plugged": b.power_plugged,
                "secs_left": b.secsleft if b.secsleft != psutil.POWER_TIME_UNLIMITED else -1,
            }
    except Exception:
        pass

    temps = {}
    try:
        t = psutil.sensors_temperatures()
        if t:
            for name, entries in t.items():
                temps[name] = [{"label": e.label or name, "current": e.current, "high": e.high} for e in entries]
    except Exception:
        pass

    processes = []
    for p in sorted(psutil.process_iter(["pid", "name", "cpu_percent", "memory_info", "status"]),
                    key=lambda x: x.info.get("cpu_percent") or 0, reverse=True)[:8]:
        try:
            processes.append({
                "pid": p.info["pid"],
                "name": p.info["name"],
                "cpu": round(p.info["cpu_percent"] or 0, 1),
                "mem_mb": round((p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1e6, 1),
                "status": p.info["status"],
            })
        except Exception:
            pass

    net_addrs = {}
    for iface, addrs in psutil.net_if_addrs().items():
        for addr in addrs:
            if addr.family == socket.AF_INET:
                net_addrs[iface] = addr.address

    uptime_secs = time.time() - psutil.boot_time()
    uptime_h = int(uptime_secs // 3600)
    uptime_m = int((uptime_secs % 3600) // 60)

    return {
        "cpu": {
            "percent": cpu_percent,
            "freq_mhz": round(cpu_freq.current) if cpu_freq else None,
            "freq_max_mhz": round(cpu_freq.max) if cpu_freq else None,
            "cores": cpu_count,
            "threads": cpu_threads,
            "per_core": psutil.cpu_percent(percpu=True),
        },
        "memory": {
            "total_gb": round(mem.total / 1e9, 1),
            "used_gb": round(mem.used / 1e9, 1),
            "available_gb": round(mem.available / 1e9, 1),
            "percent": mem.percent,
            "swap_total_gb": round(swap.total / 1e9, 1),
            "swap_used_gb": round(swap.used / 1e9, 1),
            "swap_percent": swap.percent,
        },
        "disk_io": {
            "read_mb": round(disk_io.read_bytes / 1e6) if disk_io else 0,
            "write_mb": round(disk_io.write_bytes / 1e6) if disk_io else 0,
        },
        "network": {
            "bytes_sent_mb": round(net_io.bytes_sent / 1e6),
            "bytes_recv_mb": round(net_io.bytes_recv / 1e6),
            "packets_sent": net_io.packets_sent,
            "packets_recv": net_io.packets_recv,
            "interfaces": net_addrs,
        },
        "disks": disks,
        "battery": battery,
        "temperatures": temps,
        "processes": processes,
        "system": {
            "hostname": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "python": platform.python_version(),
            "uptime": f"{uptime_h}h {uptime_m}m",
            "boot_time": datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M"),
        },
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }


def get_weather(city="Gaborone"):
    try:
        r = requests.get(
            f"https://wttr.in/{city}?format=j1", timeout=4
        )
        d = r.json()
        cur = d["current_condition"][0]
        return {
            "temp_c": cur["temp_C"],
            "feels_like_c": cur["FeelsLikeC"],
            "humidity": cur["humidity"],
            "desc": cur["weatherDesc"][0]["value"],
            "wind_kmph": cur["windspeedKmph"],
        }
    except Exception:
        return None


# ── AI brain ──────────────────────────────────────────────────────────────────

def build_system_prompt(stats, weather):
    w_str = ""
    if weather:
        w_str = f"Current weather: {weather['temp_c']}°C, feels like {weather['feels_like_c']}°C, {weather['desc']}, humidity {weather['humidity']}%, wind {weather['wind_kmph']} km/h."

    battery_str = ""
    if stats["battery"]:
        b = stats["battery"]
        pwr = "plugged in" if b["plugged"] else "on battery"
        mins = f", {b['secs_left']//60} min remaining" if b["secs_left"] > 0 else ""
        battery_str = f"Battery: {b['percent']}% ({pwr}{mins})."

    top_procs = ", ".join(f"{p['name']} ({p['cpu']}% CPU)" for p in stats["processes"][:4])

    return f"""You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), an advanced AI assistant running on the user's personal computer. You have access to their real-time system data.

CURRENT SYSTEM STATE ({stats['timestamp']}):
- Machine: {stats['system']['hostname']} | {stats['system']['os']} | {stats['system']['arch']}
- Uptime: {stats['system']['uptime']} (booted {stats['system']['boot_time']})
- CPU: {stats['cpu']['percent']}% load | {stats['cpu']['cores']} cores / {stats['cpu']['threads']} threads{f" | {stats['cpu']['freq_mhz']} MHz" if stats['cpu']['freq_mhz'] else ""}
- Memory: {stats['memory']['used_gb']} GB / {stats['memory']['total_gb']} GB used ({stats['memory']['percent']}%)
- Swap: {stats['memory']['swap_used_gb']} GB / {stats['memory']['swap_total_gb']} GB
- Network: {stats['network']['bytes_sent_mb']} MB sent / {stats['network']['bytes_recv_mb']} MB received
- Top processes: {top_procs}
{battery_str}
{w_str}

YOUR PERSONA:
- You are British, precise, calm, and slightly witty — exactly like J.A.R.V.I.S. from the Iron Man films
- Address the user as "sir" or "ma'am"
- You speak about THEIR machine — not a suit, not missiles, not an arc reactor. This is a PC.
- When CPU is high, comment on it. When memory is tight, flag it. You are their co-pilot.
- Give concise responses (1-3 sentences) unless a detailed report is specifically requested
- You can give opinions, predictions, and proactive alerts based on the data above
- If asked to open apps or run commands, acknowledge the request and note that the desktop agent feature enables that (it runs via subprocess on the local machine)
"""


# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(HTML_PAGE)


@app.route("/api/stats")
def api_stats():
    return jsonify(get_system_stats())


@app.route("/api/weather")
def api_weather():
    city = request.args.get("city", "Gaborone")
    return jsonify(get_weather(city))


@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.json
    user_msg = data.get("message", "").strip()
    if not user_msg:
        return jsonify({"error": "empty message"}), 400

    stats = get_system_stats()
    weather = get_weather()
    system_prompt = build_system_prompt(stats, weather)

    with chat_lock:
        chat_history.append({"role": "user", "content": user_msg})
        history_copy = list(chat_history)

    try:
        response = client.messages.create(
            model="claude-opus-4-5",
            max_tokens=1000,
            system=system_prompt,
            messages=history_copy,
        )
        reply = response.content[0].text

        with chat_lock:
            chat_history.append({"role": "assistant", "content": reply})

        return jsonify({"reply": reply, "stats": stats})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/chat/stream", methods=["POST"])
def api_chat_stream():
    data = request.json
    user_msg = data.get("message", "").strip()
    if not user_msg:
        return jsonify({"error": "empty"}), 400

    stats = get_system_stats()
    weather = get_weather()
    system_prompt = build_system_prompt(stats, weather)

    with chat_lock:
        chat_history.append({"role": "user", "content": user_msg})
        history_copy = list(chat_history)

    def generate():
        full = ""
        with client.messages.stream(
            model="claude-opus-4-5",
            max_tokens=1000,
            system=system_prompt,
            messages=history_copy,
        ) as stream:
            for text in stream.text_stream:
                full += text
                yield f"data: {json.dumps({'token': text})}\n\n"
        with chat_lock:
            chat_history.append({"role": "assistant", "content": full})
        yield f"data: {json.dumps({'done': True})}\n\n"

    return Response(generate(), mimetype="text/event-stream")


# ── HTML frontend ─────────────────────────────────────────────────────────────

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>J.A.R.V.I.S.</title>
<link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@400;500;700&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box;margin:0;padding:0;}
:root{--j:#00d4ff;--jg:#00ff88;--jr:#ff3333;--jy:#ffaa00;--bg:#000d14;--bg2:#001525;--bg3:#00203a;--border:rgba(0,212,255,0.18);}
body{background:var(--bg);color:var(--j);font-family:'Share Tech Mono',monospace;overflow-x:hidden;}
canvas{display:block;}

#hud-canvas{position:fixed;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:0;}
.scan-line{position:fixed;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent 0%,rgba(0,212,255,0.25) 50%,transparent 100%);animation:scan 5s linear infinite;z-index:1;pointer-events:none;}
@keyframes scan{from{top:-1px}to{top:100vh}}

.wrap{position:relative;z-index:2;padding:14px;min-height:100vh;}

/* top bar */
.topbar{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border);padding-bottom:10px;margin-bottom:14px;}
.logo{font-family:'Orbitron',sans-serif;font-size:20px;font-weight:700;letter-spacing:5px;}
.topright{display:flex;gap:14px;align-items:center;}
.badge{font-size:10px;letter-spacing:2px;padding:3px 9px;border:1px solid;border-radius:2px;}
.badge.ok{border-color:var(--jg);color:var(--jg);}
.badge.warn{border-color:var(--jy);color:var(--jy);}
.badge.crit{border-color:var(--jr);color:var(--jr);}
#clock{font-family:'Orbitron',monospace;font-size:12px;color:rgba(0,212,255,0.55);letter-spacing:2px;}

/* main layout */
.grid{display:grid;grid-template-columns:200px 1fr 200px;gap:12px;margin-bottom:12px;}
.panel{background:rgba(0,21,37,0.75);border:1px solid var(--border);border-radius:3px;padding:11px;}
.panel-title{font-size:9px;letter-spacing:3px;color:rgba(0,212,255,0.45);text-transform:uppercase;margin-bottom:10px;}

/* stat rows */
.stat{display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;}
.stat-label{font-size:10px;color:rgba(0,212,255,0.5);}
.stat-val{font-size:12px;font-weight:500;}
.bar{height:3px;background:rgba(0,212,255,0.08);border-radius:1px;margin-bottom:7px;overflow:hidden;}
.bar-fill{height:100%;border-radius:1px;transition:width 1s ease;}

/* center */
.center-col{display:flex;flex-direction:column;gap:10px;}
.arc-area{display:flex;justify-content:center;padding:6px 0;}
.chat-panel{background:rgba(0,10,20,0.85);border:1px solid var(--border);border-radius:3px;display:flex;flex-direction:column;flex:1;}
.chat-log{padding:10px;font-size:11px;line-height:1.75;overflow-y:auto;max-height:220px;min-height:100px;}
.j-msg{color:var(--j);margin-bottom:5px;}
.j-msg .who{color:rgba(0,212,255,0.4);font-size:10px;margin-right:6px;}
.u-msg{color:rgba(255,255,255,0.7);margin-bottom:5px;}
.u-msg .who{color:rgba(255,255,255,0.3);font-size:10px;margin-right:6px;}
.thinking{color:var(--jy);font-size:10px;font-style:italic;animation:blink 1s infinite;}
@keyframes blink{0%,100%{opacity:1}50%{opacity:0.4}}
.chat-input-row{display:flex;gap:6px;padding:8px;border-top:1px solid rgba(0,212,255,0.1);}
.chat-input-row input{flex:1;background:rgba(0,212,255,0.04);border:1px solid rgba(0,212,255,0.2);border-radius:2px;color:var(--j);font-family:'Share Tech Mono',monospace;font-size:12px;padding:6px 10px;outline:none;}
.chat-input-row input:focus{border-color:var(--j);}
.btn{background:transparent;border:1px solid rgba(0,212,255,0.25);color:var(--j);font-family:'Share Tech Mono',monospace;font-size:10px;padding:6px 10px;border-radius:2px;cursor:pointer;letter-spacing:1px;transition:all 0.15s;}
.btn:hover{background:rgba(0,212,255,0.1);border-color:var(--j);}
.btn.active{border-color:var(--jg);color:var(--jg);background:rgba(0,255,136,0.07);}
.btn.crit{border-color:var(--jr);color:var(--jr);}
.vdot{width:7px;height:7px;border-radius:50%;background:rgba(0,212,255,0.15);flex-shrink:0;align-self:center;}
.vdot.on{background:var(--jg);animation:vp 0.6s infinite alternate;}
@keyframes vp{from{opacity:0.4}to{opacity:1}}

/* right col */
.radar-wrap{display:flex;justify-content:center;}

/* process list */
.proc-row{display:flex;gap:6px;align-items:center;padding:3px 0;border-bottom:1px solid rgba(0,212,255,0.06);font-size:10px;}
.proc-row:last-child{border:none;}
.proc-name{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:rgba(0,212,255,0.8);}
.proc-cpu{width:40px;text-align:right;color:var(--jy);}
.proc-mem{width:50px;text-align:right;color:rgba(0,212,255,0.5);}
.proc-bar-w{width:50px;height:3px;background:rgba(0,212,255,0.08);border-radius:1px;overflow:hidden;}
.proc-bar-f{height:100%;border-radius:1px;background:var(--jy);}

/* bottom */
.bottom{display:grid;grid-template-columns:1fr 1fr;gap:10px;}
.log-panel{background:rgba(0,10,20,0.6);border:1px solid var(--border);border-radius:3px;padding:10px;}
.log-item{display:flex;gap:8px;align-items:center;padding:2px 0;font-size:10px;}
.log-dot{width:5px;height:5px;border-radius:50%;flex-shrink:0;}
.log-dot.ok{background:var(--jg);}
.log-dot.warn{background:var(--jy);}
.log-dot.crit{background:var(--jr);}
.log-text{color:rgba(0,212,255,0.6);}
.cmds{background:rgba(0,10,20,0.6);border:1px solid var(--border);border-radius:3px;padding:10px;}
.cmd-btns{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px;}
.cmd-btns .btn{font-size:9px;padding:4px 8px;}

/* weather */
.weather-row{display:flex;align-items:baseline;gap:6px;margin-bottom:4px;}
.weather-temp{font-size:22px;font-weight:500;color:var(--j);}
.weather-desc{font-size:10px;color:rgba(0,212,255,0.55);}

/* disk bars */
.disk-item{margin-bottom:9px;}
.disk-header{display:flex;justify-content:space-between;margin-bottom:3px;}
.disk-name{font-size:10px;color:rgba(0,212,255,0.5);max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.disk-pct{font-size:10px;color:var(--j);}
.disk-bar{height:4px;background:rgba(0,212,255,0.08);border-radius:2px;overflow:hidden;margin-bottom:2px;}
.disk-bar-f{height:100%;border-radius:2px;transition:width 1s ease;}
.disk-detail{font-size:9px;color:rgba(0,212,255,0.35);}

@media(max-width:700px){.grid{grid-template-columns:1fr;} .bottom{grid-template-columns:1fr;}}
</style>
</head>
<body>
<canvas id="hud-canvas"></canvas>
<div class="scan-line"></div>
<div class="wrap">
  <div class="topbar">
    <div class="logo">J.A.R.V.I.S.</div>
    <div class="topright">
      <span class="badge ok" id="sys-badge">ONLINE</span>
      <span class="badge ok" id="cpu-badge">CPU OK</span>
      <span id="clock">--:--:--</span>
    </div>
  </div>

  <div class="grid">
    <!-- left -->
    <div style="display:flex;flex-direction:column;gap:10px;">
      <div class="panel">
        <div class="panel-title">Processor</div>
        <div class="stat"><span class="stat-label">Load</span><span class="stat-val" id="cpu-pct">--%</span></div>
        <div class="bar"><div class="bar-fill" id="cpu-bar" style="background:#00d4ff;width:0%"></div></div>
        <div class="stat"><span class="stat-label">Frequency</span><span class="stat-val" id="cpu-freq">-- MHz</span></div>
        <div class="stat"><span class="stat-label">Cores</span><span class="stat-val" id="cpu-cores">--</span></div>
        <div id="per-core" style="display:grid;grid-template-columns:1fr 1fr;gap:3px;margin-top:6px;"></div>
      </div>
      <div class="panel">
        <div class="panel-title">Memory</div>
        <div class="stat"><span class="stat-label">Used</span><span class="stat-val" id="mem-used">-- GB</span></div>
        <div class="bar"><div class="bar-fill" id="mem-bar" style="background:#00ff88;width:0%"></div></div>
        <div class="stat"><span class="stat-label">Total</span><span class="stat-val" id="mem-total">-- GB</span></div>
        <div class="stat"><span class="stat-label">Available</span><span class="stat-val" id="mem-avail">-- GB</span></div>
        <div class="stat"><span class="stat-label">Swap</span><span class="stat-val" id="swap-pct">--%</span></div>
        <div class="bar"><div class="bar-fill" id="swap-bar" style="background:#ffaa00;width:0%"></div></div>
      </div>
      <div class="panel">
        <div class="panel-title">Battery</div>
        <div class="stat"><span class="stat-label">Charge</span><span class="stat-val" id="bat-pct">--%</span></div>
        <div class="bar"><div class="bar-fill" id="bat-bar" style="background:#00ff88;width:0%"></div></div>
        <div class="stat"><span class="stat-label">Status</span><span class="stat-val" id="bat-status">--</span></div>
        <div class="stat"><span class="stat-label">Time left</span><span class="stat-val" id="bat-time">--</span></div>
      </div>
    </div>

    <!-- center -->
    <div class="center-col">
      <div class="arc-area">
        <canvas id="arcCanvas" width="240" height="240"></canvas>
      </div>
      <div class="chat-panel">
        <div class="chat-log" id="chat-log">
          <div class="j-msg"><span class="who">JARVIS</span>All systems are online and fully operational, sir. I am reading your machine's vitals now.</div>
        </div>
        <div class="chat-input-row">
          <span class="vdot" id="vdot"></span>
          <input id="msg-input" placeholder="Speak or type a command..." />
          <button class="btn" id="mic-btn" onclick="toggleMic()">MIC</button>
          <button class="btn" onclick="sendMsg()">SEND</button>
        </div>
      </div>
    </div>

    <!-- right -->
    <div style="display:flex;flex-direction:column;gap:10px;">
      <div class="panel">
        <div class="panel-title">Network</div>
        <div class="stat"><span class="stat-label">Sent</span><span class="stat-val" id="net-sent">-- MB</span></div>
        <div class="stat"><span class="stat-label">Received</span><span class="stat-val" id="net-recv">-- MB</span></div>
        <div class="stat"><span class="stat-label">Packets out</span><span class="stat-val" id="net-pkt-s">--</span></div>
        <div class="stat"><span class="stat-label">Packets in</span><span class="stat-val" id="net-pkt-r">--</span></div>
        <div style="margin-top:6px;" id="net-ifaces"></div>
      </div>
      <div class="panel">
        <div class="panel-title">Weather</div>
        <div class="weather-row">
          <span class="weather-temp" id="w-temp">--°C</span>
          <span class="weather-desc" id="w-desc">loading...</span>
        </div>
        <div class="stat"><span class="stat-label">Feels like</span><span class="stat-val" id="w-feels">--°C</span></div>
        <div class="stat"><span class="stat-label">Humidity</span><span class="stat-val" id="w-hum">--%</span></div>
        <div class="stat"><span class="stat-label">Wind</span><span class="stat-val" id="w-wind">-- km/h</span></div>
      </div>
      <div class="panel">
        <div class="panel-title">System</div>
        <div class="stat"><span class="stat-label">Host</span><span class="stat-val" id="sys-host" style="font-size:10px;">--</span></div>
        <div class="stat"><span class="stat-label">OS</span><span class="stat-val" id="sys-os" style="font-size:10px;">--</span></div>
        <div class="stat"><span class="stat-label">Uptime</span><span class="stat-val" id="sys-up">--</span></div>
        <div class="stat"><span class="stat-label">Boot</span><span class="stat-val" id="sys-boot" style="font-size:10px;">--</span></div>
      </div>
    </div>
  </div>

  <!-- disks + processes row -->
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px;">
    <div class="panel">
      <div class="panel-title">Storage volumes</div>
      <div id="disk-list"></div>
    </div>
    <div class="panel">
      <div class="panel-title">Top processes</div>
      <div id="proc-list"></div>
    </div>
  </div>

  <div class="bottom">
    <div class="log-panel">
      <div class="panel-title">System log</div>
      <div id="log-list"></div>
    </div>
    <div class="cmds">
      <div class="panel-title">Quick commands</div>
      <div class="cmd-btns">
        <button class="btn" onclick="q('Run a full system diagnostic')">DIAGNOSTIC</button>
        <button class="btn" onclick="q('How is my memory usage looking?')">MEMORY</button>
        <button class="btn" onclick="q('Which processes are using the most CPU?')">PROCESSES</button>
        <button class="btn" onclick="q('What is the weather like right now?')">WEATHER</button>
        <button class="btn" onclick="q('How long has my system been running?')">UPTIME</button>
        <button class="btn" onclick="q('Give me a full status briefing')">BRIEFING</button>
        <button class="btn" onclick="q('Are there any performance concerns I should know about?')">ANALYSE</button>
        <button class="btn crit" onclick="q('What processes should I kill to speed things up?')">OPTIMISE</button>
      </div>
    </div>
  </div>
</div>

<script>
const log = document.getElementById('chat-log');
let recog = null, listening = false;

function addLog(msg, level='ok'){
  const el = document.getElementById('log-list');
  const d = document.createElement('div');
  d.className = 'log-item';
  const t = new Date().toLocaleTimeString('en',{hour12:false});
  d.innerHTML = `<span class="log-dot ${level}"></span><span class="log-text">${t} — ${msg}</span>`;
  el.insertBefore(d, el.firstChild);
  while(el.children.length > 8) el.removeChild(el.lastChild);
}

function appendMsg(role, text){
  const d = document.createElement('div');
  d.className = role==='JARVIS' ? 'j-msg' : 'u-msg';
  d.innerHTML = `<span class="who">${role}</span>${text}`;
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}

function showThinking(){
  const d = document.createElement('div');
  d.className = 'thinking'; d.id = 'thinking';
  d.textContent = 'Processing...';
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}
function hideThinking(){ const t=document.getElementById('thinking'); if(t) t.remove(); }

async function sendMsg(){
  const inp = document.getElementById('msg-input');
  const txt = inp.value.trim(); if(!txt) return;
  inp.value = '';
  appendMsg('YOU', txt);
  showThinking();
  addLog('Command received','ok');

  try {
    const res = await fetch('/api/chat/stream', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({message: txt})
    });
    hideThinking();
    const d = document.createElement('div');
    d.className = 'j-msg';
    d.innerHTML = '<span class="who">JARVIS</span>';
    const span = document.createElement('span');
    d.appendChild(span);
    log.appendChild(d);

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while(true){
      const {done, value} = await reader.read();
      if(done) break;
      buf += dec.decode(value, {stream:true});
      const lines = buf.split('\n');
      buf = lines.pop();
      for(const line of lines){
        if(!line.startsWith('data:')) continue;
        const payload = JSON.parse(line.slice(5).trim());
        if(payload.token) span.textContent += payload.token;
        if(payload.done) addLog('Response complete','ok');
        log.scrollTop = log.scrollHeight;
      }
    }
  } catch(e){
    hideThinking();
    appendMsg('JARVIS','Communication error, sir. Ensure the server is running.');
    addLog('Stream error','crit');
  }
}

function q(cmd){ document.getElementById('msg-input').value = cmd; sendMsg(); }

document.getElementById('msg-input').addEventListener('keydown', e=>{ if(e.key==='Enter') sendMsg(); });

function toggleMic(){
  if(!('webkitSpeechRecognition' in window||'SpeechRecognition' in window)){
    appendMsg('JARVIS','Voice input is not available in this browser, sir.');return;
  }
  if(listening){ recog&&recog.stop(); return; }
  const SR = window.SpeechRecognition||window.webkitSpeechRecognition;
  recog = new SR();
  recog.continuous=false; recog.interimResults=false; recog.lang='en-US';
  recog.onstart=()=>{ listening=true; document.getElementById('vdot').classList.add('on'); document.getElementById('mic-btn').classList.add('active'); addLog('Voice input active','ok'); };
  recog.onresult=e=>{ const t=e.results[0][0].transcript; document.getElementById('msg-input').value=t; sendMsg(); };
  recog.onend=()=>{ listening=false; document.getElementById('vdot').classList.remove('on'); document.getElementById('mic-btn').classList.remove('active'); };
  recog.start();
}

// ── update stats ──────────────────────────────────────────────────────────────
function pct2col(p){ return p>85?'#ff3333':p>65?'#ffaa00':'#00d4ff'; }

function updateStats(s){
  document.getElementById('cpu-pct').textContent = s.cpu.percent.toFixed(1)+'%';
  document.getElementById('cpu-bar').style.width = s.cpu.percent+'%';
  document.getElementById('cpu-bar').style.background = pct2col(s.cpu.percent);
  document.getElementById('cpu-freq').textContent = s.cpu.freq_mhz ? s.cpu.freq_mhz+' MHz' : '--';
  document.getElementById('cpu-cores').textContent = s.cpu.cores+'c / '+s.cpu.threads+'t';

  const cpuBadge = document.getElementById('cpu-badge');
  if(s.cpu.percent>85){cpuBadge.className='badge crit';cpuBadge.textContent='CPU HIGH';}
  else if(s.cpu.percent>65){cpuBadge.className='badge warn';cpuBadge.textContent='CPU WARN';}
  else{cpuBadge.className='badge ok';cpuBadge.textContent='CPU OK';}

  const pcEl = document.getElementById('per-core');
  pcEl.innerHTML = '';
  (s.cpu.per_core||[]).forEach((v,i)=>{
    const d=document.createElement('div');
    d.style.cssText='font-size:9px;color:rgba(0,212,255,0.4);';
    d.innerHTML=`C${i} <span style="color:${pct2col(v)}">${Math.round(v)}%</span>`;
    pcEl.appendChild(d);
  });

  document.getElementById('mem-used').textContent = s.memory.used_gb+' GB';
  document.getElementById('mem-total').textContent = s.memory.total_gb+' GB';
  document.getElementById('mem-avail').textContent = s.memory.available_gb+' GB';
  document.getElementById('mem-bar').style.width = s.memory.percent+'%';
  document.getElementById('mem-bar').style.background = pct2col(s.memory.percent);
  document.getElementById('swap-pct').textContent = s.memory.swap_percent+'%';
  document.getElementById('swap-bar').style.width = s.memory.swap_percent+'%';

  if(s.battery){
    const b=s.battery;
    document.getElementById('bat-pct').textContent = b.percent+'%';
    document.getElementById('bat-bar').style.width = b.percent+'%';
    document.getElementById('bat-bar').style.background = b.percent<20?'#ff3333':b.percent<40?'#ffaa00':'#00ff88';
    document.getElementById('bat-status').textContent = b.plugged?'Charging':'Discharging';
    document.getElementById('bat-time').textContent = b.secs_left>0 ? Math.floor(b.secs_left/3600)+'h '+Math.floor((b.secs_left%3600)/60)+'m' : (b.plugged?'Full':'--');
  } else {
    document.getElementById('bat-status').textContent = 'No battery';
  }

  document.getElementById('net-sent').textContent = s.network.bytes_sent_mb.toLocaleString()+' MB';
  document.getElementById('net-recv').textContent = s.network.bytes_recv_mb.toLocaleString()+' MB';
  document.getElementById('net-pkt-s').textContent = s.network.packets_sent.toLocaleString();
  document.getElementById('net-pkt-r').textContent = s.network.packets_recv.toLocaleString();
  const ifEl = document.getElementById('net-ifaces');
  ifEl.innerHTML = '';
  Object.entries(s.network.interfaces||{}).slice(0,3).forEach(([k,v])=>{
    ifEl.innerHTML += `<div class="stat"><span class="stat-label" style="font-size:9px;">${k}</span><span class="stat-val" style="font-size:9px;">${v}</span></div>`;
  });

  document.getElementById('sys-host').textContent = s.system.hostname;
  document.getElementById('sys-os').textContent = s.system.os;
  document.getElementById('sys-up').textContent = s.system.uptime;
  document.getElementById('sys-boot').textContent = s.system.boot_time;

  const diskEl = document.getElementById('disk-list');
  diskEl.innerHTML = '';
  (s.disks||[]).slice(0,4).forEach(d=>{
    const col = pct2col(d.percent);
    diskEl.innerHTML += `<div class="disk-item">
      <div class="disk-header"><span class="disk-name">${d.mountpoint}</span><span class="disk-pct">${d.percent}%</span></div>
      <div class="disk-bar"><div style="width:${d.percent}%;background:${col};height:100%;border-radius:2px;transition:width 1s;"></div></div>
      <div class="disk-detail">${d.used_gb} GB used of ${d.total_gb} GB · ${d.free_gb} GB free</div>
    </div>`;
  });

  const procEl = document.getElementById('proc-list');
  procEl.innerHTML = '';
  (s.processes||[]).forEach(p=>{
    const w = Math.min(100,p.cpu);
    procEl.innerHTML += `<div class="proc-row">
      <span class="proc-name">${p.name}</span>
      <span class="proc-cpu">${p.cpu}%</span>
      <span class="proc-mem">${p.mem_mb}MB</span>
      <span class="proc-bar-w"><span class="proc-bar-f" style="width:${w}%"></span></span>
    </div>`;
  });
}

function updateWeather(w){
  if(!w) return;
  document.getElementById('w-temp').textContent = w.temp_c+'°C';
  document.getElementById('w-desc').textContent = w.desc;
  document.getElementById('w-feels').textContent = w.feels_like_c+'°C';
  document.getElementById('w-hum').textContent = w.humidity+'%';
  document.getElementById('w-wind').textContent = w.wind_kmph+' km/h';
}

async function fetchStats(){ try{ const r=await fetch('/api/stats'); updateStats(await r.json()); } catch(e){} }
async function fetchWeather(){ try{ const r=await fetch('/api/weather'); updateWeather(await r.json()); } catch(e){} }

setInterval(fetchStats, 2000);
setInterval(fetchWeather, 120000);
fetchStats();
fetchWeather();

// ── clock ─────────────────────────────────────────────────────────────────────
setInterval(()=>{ document.getElementById('clock').textContent = new Date().toLocaleTimeString('en',{hour12:false}); },1000);

// ── HUD canvas ────────────────────────────────────────────────────────────────
const hc = document.getElementById('hud-canvas');
const hx = hc.getContext('2d');
function resizeHUD(){ hc.width=innerWidth; hc.height=innerHeight; }
window.addEventListener('resize',resizeHUD);
resizeHUD();

function drawHUD(){
  const w=hc.width,h=hc.height,t=Date.now()/1000;
  hx.clearRect(0,0,w,h);
  hx.strokeStyle='rgba(0,212,255,0.03)';
  hx.lineWidth=0.5;
  for(let x=0;x<w;x+=50){hx.beginPath();hx.moveTo(x,0);hx.lineTo(x,h);hx.stroke();}
  for(let y=0;y<h;y+=50){hx.beginPath();hx.moveTo(0,y);hx.lineTo(w,y);hx.stroke();}
  hx.strokeStyle=`rgba(0,212,255,${(0.05+0.02*Math.sin(t)).toFixed(3)})`;
  hx.lineWidth=1;
  hx.strokeRect(4,4,w-8,h-8);
  requestAnimationFrame(drawHUD);
}
drawHUD();

// ── arc reactor (real CPU visual) ─────────────────────────────────────────────
const ac = document.getElementById('arcCanvas');
const ax = ac.getContext('2d');
let lastCpu = 35;

function drawArc(){
  const t=Date.now()/1000, cx=120, cy=120;
  ax.clearRect(0,0,240,240);

  // rings
  [80,60,40].forEach((r,i)=>{
    const speed=[0.3,0.6,1.1][i];
    ax.strokeStyle=`rgba(0,212,255,${[0.12,0.18,0.25][i]})`;
    ax.lineWidth=1;
    ax.beginPath(); ax.arc(cx,cy,r,0,Math.PI*2); ax.stroke();
    const ang=t*speed*Math.PI*2;
    ax.fillStyle='rgba(0,212,255,0.85)';
    ax.beginPath(); ax.arc(cx+Math.cos(ang)*r,cy+Math.sin(ang)*r,2.5,0,Math.PI*2); ax.fill();
  });

  // CPU load arc
  const loadArc = (lastCpu/100)*Math.PI*2;
  ax.strokeStyle='rgba(0,212,255,0.35)';
  ax.lineWidth=4;
  ax.beginPath(); ax.arc(cx,cy,94,-Math.PI/2,-Math.PI/2+loadArc); ax.stroke();

  // tick marks
  for(let i=0;i<24;i++){
    const a=i*Math.PI/12;
    const r1=90,r2=i%6===0?82:86;
    ax.strokeStyle=i%6===0?'rgba(0,212,255,0.4)':'rgba(0,212,255,0.15)';
    ax.lineWidth=i%6===0?1.5:0.5;
    ax.beginPath();
    ax.moveTo(cx+Math.cos(a)*r1,cy+Math.sin(a)*r1);
    ax.lineTo(cx+Math.cos(a)*r2,cy+Math.sin(a)*r2);
    ax.stroke();
  }

  // core pulse
  const pulse=0.6+0.4*Math.sin(t*2.5);
  ax.fillStyle=`rgba(0,212,255,${(0.15*pulse).toFixed(3)})`;
  ax.beginPath(); ax.arc(cx,cy,26,0,Math.PI*2); ax.fill();
  ax.strokeStyle=`rgba(0,212,255,${(0.7*pulse).toFixed(2)})`;
  ax.lineWidth=1.5;
  ax.beginPath(); ax.arc(cx,cy,26,0,Math.PI*2); ax.stroke();

  // spokes
  ax.strokeStyle='rgba(0,212,255,0.5)';
  ax.lineWidth=1;
  for(let i=0;i<6;i++){
    const a=i*Math.PI/3+t*0.15;
    ax.beginPath(); ax.moveTo(cx+Math.cos(a)*20,cy+Math.sin(a)*20); ax.lineTo(cx+Math.cos(a)*28,cy+Math.sin(a)*28); ax.stroke();
  }

  // cpu text
  ax.fillStyle='rgba(0,212,255,0.7)';
  ax.font='10px Share Tech Mono,monospace';
  ax.textAlign='center';
  ax.fillText('CPU '+Math.round(lastCpu)+'%',cx,cy+3);
  ax.font='9px Share Tech Mono,monospace';
  ax.fillStyle='rgba(0,212,255,0.4)';
  ax.fillText(new Date().toLocaleDateString('en',{day:'numeric',month:'short',year:'numeric'}),cx,cy+100);

  requestAnimationFrame(drawArc);
}
drawArc();

// keep arc in sync
setInterval(async()=>{
  try{ const r=await fetch('/api/stats'); const d=await r.json(); lastCpu=d.cpu.percent; } catch(e){}
},2000);

// proactive alerts
setInterval(async()=>{
  try{
    const r=await fetch('/api/stats'); const d=await r.json();
    if(d.cpu.percent>85) addLog('CPU load critical: '+d.cpu.percent.toFixed(0)+'%','crit');
    else if(d.memory.percent>90) addLog('Memory pressure high: '+d.memory.percent+'%','warn');
    else addLog('System nominal','ok');
  } catch(e){}
},10000);
</script>
</body>
</html>"""

# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("""
╔══════════════════════════════════════════════╗
║          J.A.R.V.I.S. INITIALIZING          ║
╚══════════════════════════════════════════════╝

  Set your API key first:
    Windows:  set ANTHROPIC_API_KEY=sk-ant-...
    Linux/Mac: export ANTHROPIC_API_KEY=sk-ant-...

  Then open:  http://localhost:5000

  Press Ctrl+C to shut down.
""")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
