#!/usr/bin/env python3
import argparse
import json
import os
import re
import time

import paho.mqtt.client as mqtt
import serial

MARK_PROMPT = b"\rpylon>"
MARK_BEGIN = b"\n\r@\r\r\n"
MARK_END = b"\r\n\rCommand completed successfully\r\n\r$$\r\n" + MARK_PROMPT


def mqtt_connect(server, username, password, client_id):
    client = mqtt.Client(client_id=client_id)
    if username:
        client.username_pw_set(username, password or "")
    while True:
        try:
            client.connect(server, 1883, 60)
            client.loop_start()
            return client
        except Exception as exc:
            print(f"MQTT connection failed: {exc}; retrying in 5 seconds", flush=True)
            time.sleep(5)


def serial_command(device, command, retries=2, checkframe=True):
    mark_end = MARK_END if checkframe else MARK_PROMPT
    last_error = None

    for attempt in range(retries + 1):
        try:
            with serial.Serial(
                port=device,
                baudrate=115200,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=1,
                write_timeout=2,
            ) as port:
                port.write(command.encode("ascii") + b"\\n")
                port.flush()

                response = bytearray()
                deadline = time.monotonic() + 8
                while mark_end not in response:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Timed out waiting for Pylontech response")
                    chunk = port.read(256)
                    if chunk:
                        response.extend(chunk)

                raw = bytes(response).rstrip()
                if checkframe:
                    expected_start = command.encode("ascii") + MARK_BEGIN
                    if not raw.startswith(expected_start) or not raw.endswith(mark_end):
                        raise ValueError("Pylontech response frame is incomplete or invalid")
                    raw = raw[len(expected_start):-len(mark_end)]
                return raw.decode("ascii", errors="replace")

        except Exception as exc:
            last_error = exc
            print(
                f"Serial command attempt {attempt + 1}/{retries + 1} failed: {exc}",
                flush=True,
            )

            # Giữ cơ chế phục hồi của bản gốc: gửi lệnh rỗng để đưa console
            # về prompt pylon> trước khi thử lại lệnh chính.
            if attempt < retries:
                try:
                    serial_command(device, "", retries=0, checkframe=False)
                except Exception as recovery_exc:
                    print(f"Serial prompt recovery failed: {recovery_exc}", flush=True)
                time.sleep(0.1)

    raise RuntimeError(f"Unable to send Pylontech command {command!r}: {last_error}")


def get_power(device):
    response = serial_command(device, "pwr")
    lines = [line.rstrip("\\r") for line in response.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("Pylontech returned an empty power table")

    colstart = [0]
    for match in re.findall(r"([^ ]+ +)", lines[0]):
        colstart.append(colstart[-1] + len(match))

    def getcell(line, cellno):
        start = min(len(line), colstart[cellno])
        end = min(len(line), colstart[cellno + 1] if cellno + 1 < len(colstart) else len(line))
        return line[start:end].strip()

    headers = [getcell(lines[0], i) for i in range(len(colstart))]
    items = []
    for line in lines[1:]:
        values = [getcell(line, i) for i in range(len(colstart))]
        item = dict(zip(headers, values))
        if not item or item.get("Base.St") == "Absent":
            continue
        for key in ("Power", "Volt", "Curr", "Tempr", "Tlow", "Thigh", "Vlow", "Vhigh", "MosTempr"):
            try:
                item[key] = int(item[key])
            except (KeyError, TypeError, ValueError):
                pass
        try:
            item["Coulomb"] = int(str(item["Coulomb"]).rstrip("%"))
        except (KeyError, TypeError, ValueError):
            pass
        items.append(item)
    if not items:
        raise RuntimeError(f"No active battery modules found in Pylontech response: {response}")
    return items


def main(device, mqtt_server, mqtt_user, mqtt_pass, mqtt_client_id, mqtt_topic, sleep_iteration=5):
    client = mqtt_connect(mqtt_server, mqtt_user, mqtt_pass, mqtt_client_id)
    print(f"Monitoring Pylontech on {device}; MQTT topic: {mqtt_topic}", flush=True)
    try:
        while True:
            started = time.monotonic()
            try:
                data = json.dumps(get_power(device))
                info = client.publish(mqtt_topic, data, qos=0, retain=True)
                info.wait_for_publish(timeout=5)
                print(f"Published {len(data)} bytes to {mqtt_topic}", flush=True)
            except Exception as exc:
                print(f"Read/publish error: {exc}", flush=True)
                try:
                    if not client.is_connected():
                        client.reconnect()
                except Exception as mqtt_exc:
                    print(f"MQTT reconnect failed: {mqtt_exc}", flush=True)
            time.sleep(max(0, sleep_iteration - (time.monotonic() - started)))
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    def env(name, default=None):
        value = os.environ.get(name)
        return value if value not in (None, "") else default

    parser = argparse.ArgumentParser(description="Read Pylontech console data and publish it to MQTT.")
    parser.add_argument("--device", default=env("DEVICE"), required=not bool(env("DEVICE")))
    parser.add_argument("--mqtt-server", default=env("MQTT_SERVER", "core-mosquitto"))
    parser.add_argument("--mqtt-user", default=env("MQTT_USER", ""))
    parser.add_argument("--mqtt-pass", default=env("MQTT_PASS", ""))
    parser.add_argument("--mqtt-client-id", default=env("MQTT_CLIENT_ID", "pylontech-monitor"))
    parser.add_argument("--mqtt-topic", default=env("MQTT_TOPIC", "power/pylon"))
    parser.add_argument("--sleep-iteration", type=float, default=float(env("SLEEP_ITERATION", "5")))
    args = parser.parse_args()
    main(args.device, args.mqtt_server, args.mqtt_user, args.mqtt_pass,
         args.mqtt_client_id, args.mqtt_topic, args.sleep_iteration)
