import network, time, urequests, json
from machine import Pin, reset
import dht

# ---------- USER CONFIG ----------
WIFI_SSID     = "Robotic WIFI"
WIFI_PASSWORD = "rbtWIFI@2025"

BOT_TOKEN     = "8338038833:AAELpoloHMq4KTvTqxnSR-_kmmMNevJI6lQ"
ALLOWED_CHAT_IDS = {-4700463333}  #group id

RELAY_PIN = 2
SENSOR_PIN = 4   # GPIO4 for DHT22
RELAY_ACTIVE_LOW = False
POLL_TIMEOUT_S = 1
DEBUG = True
# ---------------------------------

API = "https://api.telegram.org/bot" + BOT_TOKEN
relay = Pin(RELAY_PIN, Pin.OUT)
sensor = dht.DHT11(Pin(SENSOR_PIN))

relay_updates = False   # <--- NEW FLAG
last_temp = None        # <--- NEW: Track last temperature sent

def _urlencode(d):
    parts = []
    for k, v in d.items():
        if isinstance(v, int):
            v = str(v)
        s = str(v)
        s = s.replace("%", "%25").replace(" ", "%20").replace("\n", "%0A")
        s = s.replace("&", "%26").replace("?", "%3F").replace("=", "%3D")
        parts.append(str(k) + "=" + s)
    return "&".join(parts)

def log(*args):
    if DEBUG:
        print(*args)

# ---- relay control ----
def relay_on():  relay.value(0 if RELAY_ACTIVE_LOW else 1)
def relay_off(): relay.value(1 if RELAY_ACTIVE_LOW else 0)
def relay_is_on(): return (relay.value() == 0) if RELAY_ACTIVE_LOW else (relay.value() == 1)

# ---- Wi-Fi ----
def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting Wi-Fi...")
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        t0 = time.time()
        while not wlan.isconnected():
            if time.time() - t0 > 25:
                raise RuntimeError("Wi-Fi connect timeout")
            time.sleep(0.25)
    print("Wi-Fi OK:", wlan.ifconfig())
    return wlan

# ---- Telegram API ----
def send_message(chat_id, text):
    try:
        url = API + "/sendMessage?" + _urlencode({"chat_id": chat_id, "text": text})
        r = urequests.get(url)
        _ = r.text  # drain
        r.close()
        log("send_message OK to", chat_id)
    except Exception as e:
        print("send_message error:", e)

def get_updates(offset=None, timeout=POLL_TIMEOUT_S):
    qs = {"timeout": timeout}
    if offset is not None:
        qs["offset"] = offset
    url = API + "/getUpdates?" + _urlencode(qs)
    try:
        r = urequests.get(url)
        data = r.json()
        r.close()
        if not data.get("ok"):
            print("getUpdates not ok:", data)
            return []
        return data.get("result", [])
    except Exception as e:
        print("get_updates error:", e)
        return []

# ---- Sensor reading ----
def read_sensor():
    try:
        sensor.measure()
        temp = sensor.temperature()
        hum = sensor.humidity()
        return temp, hum
    except Exception as e:
        return None, None

# ---- Command handler ----
def handle_cmd(chat_id, text):
    global relay_updates, last_temp
    t = (text or "").strip().lower()
    if t in ("/on", "on"):
        relay_on()
        relay_updates = True
        last_temp = None  # Reset last temperature when starting updates
        send_message(chat_id, "Relay: ON\n📡 Sending T/H updates when temp > 30°C")
    elif t in ("/off", "off"):
        relay_off()
        relay_updates = False
        send_message(chat_id, "Relay: OFF\n⛔️ Stopped T/H updates")
    elif t in ("/status", "status"):
        temp, hum = read_sensor()
        send_message(chat_id, "Relay is " + ("ON" if relay_is_on() else "OFF") +
                     ("\n🌡 {:.2f}°C\n💧 {:.2f}%".format(temp, hum) if temp else ""))
    elif t in ("/whoami", "whoami"):
        send_message(chat_id, "Your chat id is: {}".format(chat_id))
    elif t in ("/start", "/help", "help"):
        send_message(chat_id, "Commands:\n/on → Start relay + updates\n/off → Stop relay + updates\n/status → Report once")
    else:
        send_message(chat_id, "Unknown. Try /on, /off, /status")

def main():
    connect_wifi()
    relay_off()

    last_id = None
    old = get_updates(timeout=1)
    if old:
        last_id = old[-1]["update_id"]

    print("Bot running. Waiting for commands…")
    global ALLOWED_CHAT_IDS, relay_updates, last_temp

    while True:
        try:
            if not network.WLAN(network.STA_IF).isconnected():
                connect_wifi()
        except:
            pass

        updates = get_updates(offset=(last_id + 1) if last_id is not None else None)
        for u in updates:
            last_id = u["update_id"]
            msg = u.get("message") or u.get("edited_message")
            if not msg:
                continue
            chat_id = msg["chat"]["id"]
            text = msg.get("text", "")
            log("From", chat_id, ":", text)

            # Auto-learn the first chat id if none set
            if not ALLOWED_CHAT_IDS:
                ALLOWED_CHAT_IDS = {chat_id}
                log("Learned ALLOWED_CHAT_IDS =", ALLOWED_CHAT_IDS)
                send_message(chat_id, "Authorized. You can now control the relay and sensor.")

            if chat_id not in ALLOWED_CHAT_IDS:
                send_message(chat_id, "Not authorized.")
                continue

            handle_cmd(chat_id, text)

        # 🚨 Periodic updates when relay is ON and temperature > 30°C
        if relay_updates:
            temp, hum = read_sensor()
            if temp is not None and hum is not None:
                # Only send update if temperature is above 30°C
                if temp > 30:
                    # Only send if temperature has changed significantly (0.5°C threshold)
                    if last_temp is None or abs(temp - last_temp) >= 0.5:
                        for cid in ALLOWED_CHAT_IDS:
                            send_message(cid, "🌡 {:.2f}°C\n💧 {:.2f}%".format(temp, hum))
                        last_temp = temp  # Update last sent temperature
            time.sleep(2)  # Increased sleep time to 5 seconds to avoid spamming
        else:
            time.sleep(1)

try:
    main()
except Exception as e:
    print("Fatal error:", e)
    time.sleep(5)
    reset()