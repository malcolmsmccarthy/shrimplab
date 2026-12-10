#!/usr/bin/env python3
"""ShrimpLab ingest bridge: MQTT (mutual TLS) -> log_reading() over local PG socket."""
import json, ssl, sys, time, re
from datetime import datetime, timezone
import paho.mqtt.client as mqtt
import psycopg2

BROKER_HOST = "192.0.2.10"
BROKER_PORT = 8883
CA   = "/opt/tank-ingest/certs/ca.cert.pem"
CERT = "/opt/tank-ingest/certs/ingest.cert.pem"
KEY  = "/opt/tank-ingest/certs/ingest.key.pem"
DSN  = "dbname=tanklab user=tank_app"   # local socket, peer auth

TOPIC_RE = re.compile(r"^tanklab/tank(\d+)/state$")
CALL = "SELECT log_reading(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"

_db = {"conn": None}
def db_connect():
    _db["conn"] = psycopg2.connect(DSN)
    _db["conn"].autocommit = True
    sys.stderr.write("[db] connected\n"); sys.stderr.flush()

def on_connect(client, userdata, flags, rc):
    sys.stderr.write(f"[mqtt] connected rc={rc}\n"); sys.stderr.flush()
    client.subscribe("tanklab/#", qos=0)

def on_message(client, userdata, msg):
    m = TOPIC_RE.match(msg.topic)
    if not m:
        return
    tank_id = int(m.group(1))
    try:
        d = json.loads(msg.payload.decode())
    except Exception as e:
        sys.stderr.write(f"[parse] bad json on {msg.topic}: {e}\n"); return
    ts = d.get("ts")
    ts_iso = None
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and 0 < ts < 4102444800:
        try:
            ts_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            ts_iso = None
    vals = (tank_id, ts_iso, d.get("ph"), d.get("ph_raw"),
            d.get("water_temp_c", d.get("temp_c")), d.get("air_temp_c"), d.get("tds_ppm"),
            d.get("ec_us"), d.get("humidity_pct"), d.get("pressure_hpa"),
            d.get("boot_id"), d.get("uptime_s"))
    try:
        if _db["conn"] is None: db_connect()
        with _db["conn"].cursor() as cur:
            cur.execute(CALL, vals)
        sys.stderr.write(f"[db] logged tank{tank_id}\n"); sys.stderr.flush()
    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
        sys.stderr.write(f"[db] connection error, will reconnect: {e}\n"); sys.stderr.flush()
        try: _db["conn"].close()
        except Exception: pass
        _db["conn"] = None
    except Exception as e:
        sys.stderr.write(f"[db] insert rejected (message dropped): {e}\n"); sys.stderr.flush()

def main():
    db_connect()
    c = mqtt.Client(client_id="tank-ingest")
    c.tls_set(ca_certs=CA, certfile=CERT, keyfile=KEY, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    c.on_connect = on_connect
    c.on_message = on_message
    while True:
        try:
            c.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
            c.loop_forever()
        except Exception as e:
            sys.stderr.write(f"[mqtt] connect failed: {e}; retry 5s\n"); sys.stderr.flush()
            time.sleep(5)

if __name__ == "__main__":
    main()
