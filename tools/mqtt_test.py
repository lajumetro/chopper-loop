#!/usr/bin/env python3
"""Uji MQTT esp_bridge lewat EMQX Cloud.

Contoh:
  pip install paho-mqtt
  python tools/mqtt_test.py --host hostname.emqxsl.com --username dashboard-buck01
  python tools/mqtt_test.py --host hostname.emqxsl.com --username dashboard-buck01 --cmd "VSET 5.2"

Password ditanyakan secara tersembunyi dan tidak disimpan.
"""

import argparse
import getpass
import json
import ssl
import sys
import time
import uuid

try:
    import paho.mqtt.client as mqtt
except ImportError:
    print("Install dulu: pip install paho-mqtt", file=sys.stderr)
    raise SystemExit(2)

BASE = "buck/buck01"


def main() -> int:
    parser = argparse.ArgumentParser(description="Uji MQTT buck01")
    parser.add_argument("--host", required=True, help="Hostname EMQX Cloud")
    parser.add_argument("--port", type=int, default=8883)
    parser.add_argument("--username", default="dashboard-buck01")
    parser.add_argument("--cmd", default="PING", help="Command yang dikirim")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    password = getpass.getpass("Password MQTT dashboard: ")
    cmd_id = f"py-{uuid.uuid4().hex[:12]}"
    ack = {}
    connected = False

    def on_connect(client, userdata, flags, reason_code, properties=None):
        nonlocal connected
        connected = reason_code == 0
        print(f"connect rc={reason_code}")
        if connected:
            client.subscribe(f"{BASE}/#", qos=1)
            payload = json.dumps({"id": cmd_id, "cmd": args.cmd})
            client.publish(f"{BASE}/cmd", payload, qos=1, retain=False)
            print(f"sent {payload}")

    def on_message(client, userdata, msg):
        text = msg.payload.decode("utf-8", errors="replace")
        print(f"{msg.topic}: {text}")
        if msg.topic == f"{BASE}/ack":
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return
            if data.get("id") == cmd_id:
                ack.update(data)

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"buck-test-{uuid.uuid4().hex[:8]}",
        protocol=mqtt.MQTTv311,
    )
    client.username_pw_set(args.username, password)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()

    deadline = time.time() + args.timeout
    while time.time() < deadline and not ack:
        time.sleep(0.1)
    client.loop_stop()
    client.disconnect()

    if not connected:
        print("Gagal connect ke broker", file=sys.stderr)
        return 1
    if not ack:
        print(f"Tidak ada ack untuk id {cmd_id} dalam {args.timeout:g} detik", file=sys.stderr)
        return 1
    print(f"ack result={ack.get('result')} reply={ack.get('reply')}")
    return 0 if ack.get("result") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
