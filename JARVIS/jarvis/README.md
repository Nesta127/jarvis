# J.A.R.V.I.S. — Personal PC Assistant

Real-time system monitor + AI co-pilot. Reads your actual CPU, RAM, disk,
network, battery, weather, and processes. Talk to it like J.A.R.V.I.S.

---

## Setup (5 minutes)

### 1. Install Python 3.8+
Download from https://python.org if you don't have it.

### 2. Install dependencies
Open a terminal in this folder and run:
```
pip install -r requirements.txt
```

### 3. Get your Anthropic API key
Go to https://console.anthropic.com → API Keys → Create key

### 4. Set the API key

**Windows (Command Prompt):**
```
set ANTHROPIC_API_KEY=sk-ant-YOUR_KEY_HERE
python jarvis.py
```

**Windows (PowerShell):**
```
$env:ANTHROPIC_API_KEY="sk-ant-YOUR_KEY_HERE"
python jarvis.py
```

**Linux / Mac:**
```
export ANTHROPIC_API_KEY=sk-ant-YOUR_KEY_HERE
python jarvis.py
```

### 5. Open in browser
Navigate to: http://localhost:5000

---

## What it shows (all real data from YOUR machine)

- CPU load, per-core breakdown, frequency
- RAM usage, swap
- Battery level, charge status, time remaining
- All disk volumes with used/free space
- Network sent/received, packet counts, interface IPs
- Top 8 processes by CPU
- Live weather (Gaborone by default — change city in jarvis.py line ~170)
- System hostname, OS, uptime, boot time

## Talking to J.A.R.V.I.S.

Type in the chat box or click MIC to use voice input (Chrome/Edge).
J.A.R.V.I.S. sees your real stats and responds in character.

Try:
- "Run a full system diagnostic"
- "Which process is killing my CPU?"
- "How much memory do I have left?"
- "What's the weather like?"
- "Give me a briefing"

---

## Changing your city for weather
Open jarvis.py and find this line near the top of `get_weather()`:
```python
def get_weather(city="Gaborone"):
```
Change `Gaborone` to your city.

---

## To run on startup (Windows)
Create a `.bat` file:
```
@echo off
set ANTHROPIC_API_KEY=sk-ant-YOUR_KEY_HERE
python C:\path\to\jarvis\jarvis.py
```
Add it to your Startup folder.
