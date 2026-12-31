#!/bin/sh
set -eu

CONFIG_PATH=/data/options.json
config() { jq -r --arg key "$1" '.[$key] // empty' "$CONFIG_PATH"; }

export DEVICE="$(config device)"
export MQTT_SERVER="$(config mqtt_server)"
export MQTT_USER="$(config mqtt_user)"
export MQTT_PASS="$(config mqtt_pass)"
export MQTT_CLIENT_ID="$(config mqtt_client_id)"
export MQTT_TOPIC="$(config mqtt_topic)"
export SLEEP_ITERATION="$(config sleep_interval)"

echo "Starting Pylontech monitor"
echo "  Device: $DEVICE"
echo "  MQTT server: $MQTT_SERVER"
echo "  MQTT topic: $MQTT_TOPIC"
echo "  Poll interval: $SLEEP_ITERATION seconds"

exec python3 /monitor.py
