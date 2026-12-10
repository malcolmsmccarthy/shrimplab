# ShrimpLab

Firmware, ingest bridge, database schema and chart script for ShrimpLab, my water-quality monitor for a Caridina
shrimp tank. The engineering documents are in [shrimplab-docs](https://github.com/malcolmsmccarthy/shrimplab-docs).

An ESP32-S3 node reads pH, TDS, water temperature, and air temperature, humidity and pressure (BME280) every 5
seconds and publishes JSON over MQTT with mutual TLS. A Python bridge subscribes and passes each reading to a
`SECURITY DEFINER` function in PostgreSQL with TimescaleDB, where row-level security keeps each owner's tanks and
readings apart. The running system had logged 2,961,631 readings by 2026-12-08.

| Folder | Contents |
|---|---|
| `firmware/` | The ESP32-S3 firmware (PlatformIO, Arduino framework) as committed on 2026-06-22, the version SL-DOC-004 Rev F describes. Copy `src/secrets.h.example` to `src/secrets.h` and fill in the Wi-Fi and TLS material. |
| `bridge/` | The MQTT-to-PostgreSQL ingest bridge: the file the running service executes. |
| `db/` | A schema-only `pg_dump` of the database from 2026-06-23: tables, the `log_reading()` function, row-level security policies and grants. |
| `chart/` | The chart script: reads a time window from the database through `psql` and draws the tank chart. |

## Names

Host, address, topic, database, role and service names are changed from the running system (the broker here is
`mqtt.home.arpa`, the database `tanklab`). Apart from that, only the version lines at the top of the
schema dump are shortened.

## AI use

The firmware was co-developed with Claude Code, Anthropic's AI coding assistant. Claude wrote the bridge and the chart
script in working sessions with me. The hardware build, wiring, calibration and on-hardware testing are mine.

## License

[MIT](LICENSE). © 2026 Malcolm McCarthy.
