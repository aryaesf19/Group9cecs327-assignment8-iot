# CECS 327 Assignment 8: Distributed IoT Query System

This project extends the Assignment 6 TCP client/server and Assignment 7
PostgreSQL database. Two teammates represent separate houses, each with a
DataNiz account, virtual devices, and an independent database. The server
answers the three supported queries while preserving device ownership and
handling DataNiz's forward-only sharing behavior.

## Files

- `client.py`, `server.py`, `query_protocol.py`: TCP client, server, the
  exact supported-query whitelist, and length-prefixed messages (a 4-byte size
  header) so long answers are never cut off.
- `config.py`: environment configuration and validation of table names.
- `db_source.py`: PostgreSQL reads, timestamp normalization, and conversion of
  DataNiz records into `Reading` objects.
- `device_registry.py`: maps DataNiz device IDs and ID aliases to device name,
  type, owning house, and source database.
- `query_service.py`: distributed retrieval, completeness handling, query
  calculations, and formatted results.
- `reading_tree.py`: AVL tree keyed by timestamp, used for time-range searches.
- `units.py`: flow and current unit normalization, liter/gallon conversion, water-per-cycle estimate, current-to-kWh
  calculation, and Pacific-time formatting.
- `test_query_service.py`, `test_units.py`, `test_device_registry.py`,
  `test_reading_tree.py`, `test_db_source.py`, `test_query_protocol.py`: checks
  for query behavior, conversions, time-indexing, metadata-to-reading
  conversion, and client/server messaging.

## Setup

Use Python 3.10 or newer. From the project directory, create a virtual
environment if desired and install the dependencies:

```bash
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in the database connection values and
house names. Keep `.env` local; do not commit database credentials. The
`.env.example` file contains placeholders and is safe to commit.

For local-only operation, set `LOCAL_DATABASE_URL` and leave the peer settings
blank. For the distributed setup, configure both database URLs, the sharing
start timestamp, and the peer device IDs from DataNiz metadata:

```dotenv
LOCAL_DATABASE_URL=postgresql://...
PEER_DATABASE_URL=postgresql://...
LOCAL_HOUSE_NAME=House A
PEER_HOUSE_NAME=House B
SHARING_START_TIME=2026-11-28T20:00:00-08:00
PEER_DEVICE_IDS=peer-parent-asset-uid-1,peer-parent-asset-uid-2
READINGS_TABLE=sensor_data_virtual
METADATA_TABLE=sensor_data_metadata
HOUSE_VOLTAGE=120
WATER_CYCLE_MINUTES=60
```

`PEER_DEVICE_IDS` must contain the teammate's device IDs as they appear in
DataNiz reading payloads, usually `parent_asset_uid`. `SHARING_START_TIME` is
the actual time sharing was enabled, not the time the database was configured.
Each house has its own start time (the time the teammate's data began arriving
in that house's database), so the two `.env` files can differ.
`MAX_READING_GAP_MINUTES` (default 10) sets the longest gap between two current
readings that still counts as energy use.

### DataNiz sharing setup

DataNiz did not offer a working share button, so each house subscribes to the
other house's devices directly:

1. The device owner gives the teammate their MQTT broker details, account, and
   device topics.
2. The teammate adds a **Custom MQTT Broker** in DataNiz with those details.
3. The teammate creates a **connection** for each topic that writes into their
   own database.
4. Record the time the first replicated reading arrived (for example,
   `SELECT MIN(time) ...` on the replicated rows) and use it as
   `SHARING_START_TIME`.

### Read-only access to the peer database

Pre-sharing history is read from the teammate's database with a read-only role,
so the query server cannot change the teammate's data. The database owner runs:

```sql
CREATE ROLE peer_reader LOGIN PASSWORD '<choose-a-password>';
GRANT CONNECT ON DATABASE <database> TO peer_reader;
GRANT USAGE ON SCHEMA public TO peer_reader;
GRANT SELECT ON sensor_data_virtual, sensor_data_metadata TO peer_reader;
```

The teammate then uses that role in `PEER_DATABASE_URL`. Share the password
privately and never commit it.

## Run

Start the server in one terminal:

```bash
python server.py
```

Start the client in another terminal:

```bash
python client.py
```

Run the full test suite from the project directory with:

```bash
python -m unittest discover -v
```

The query-service script can also be run directly with `python test_query_service.py`.

The client accepts only the three query strings defined in `query_protocol.py`.
It rejects any other input with a friendly message and displays the response
returned by the server.

## Distributed retrieval and completeness

Each database is queried as an independent source. The local database contains
the local house's history and, after DataNiz sharing is enabled, future
replicated readings from the teammate's selected devices. It does not receive
the teammate's pre-sharing history.

For a query window that starts before `SHARING_START_TIME`, the server retrieves
the teammate's missing pre-sharing records from the teammate's original
database. It takes post-sharing peer records from the local database, tags
those as replicated, and combines them with the local house's own records.
Device IDs in `PEER_DEVICE_IDS` distinguish replicated peer records from local
records. This keeps house ownership correct and avoids manually merging raw data
into a centralized database.

Replicated rows dated before `SHARING_START_TIME` are ignored, so no reading
is counted twice. Each source is fetched once per query and loaded into the AVL
tree; every time window is then an O(log n + k) range search.

Every answer reports its coverage. If the window needs pre-sharing peer history
and the peer database cannot be read, the answer is marked **INCOMPLETE**, names
the missing period, and the electricity comparison between houses is withheld
instead of comparing a full house with a partial one. If no peer is configured,
the answer is marked local-only.

## Metadata and calculations

The server reads `sensor_data_metadata` and normalizes common DataNiz field
names, including `parent_asset_uid`, `device_id`, `asset_uid`, and their
camel-case forms. Device names and sensor units come from `customAttributes`,
which nests device, board, and sensor entries; a name there takes priority over
a mistyped asset type. Replicated peer readings are labelled with the peer
database's metadata. The registry associates each ID with a device name and type;
house and database ownership come from the database source. The registry uses
a Python dictionary for constant-time average ID lookups. If the metadata
does not expose a type, the registry infers common types from names such as
`fridge`, `dishwasher`, and `ammeter`. If the metadata table has no matching
device row, the reader can also infer common appliance names from the DataNiz
`topic` and `board_name` fields in the reading payload. Query responses list
the contributing device names.

- Moisture/humidity readings are averaged and displayed as percent relative
  humidity (`% RH`).
- Dishwasher flow is normalized to liters per minute (metadata units L/min,
  gal/min, and mL/min are supported; L/min is the default). The average
  observed flow is multiplied by `WATER_CYCLE_MINUTES`, then converted to U.S.
  gallons. DataNiz does not mark cycle boundaries, so the 60-minute cycle is an
  assumption.
- Ammeter readings are normalized to amps (A or mA; A is the default). Current
  magnitude is used, because some simulated ammeters report negative values.
  Adjacent readings for each device are integrated using the trapezoidal rule:
  average current × voltage × elapsed hours ÷ 1000, skipping gaps longer than
  `MAX_READING_GAP_MINUTES`. The default voltage is 120 V and power factor is assumed to be
  1.0, so kWh is an estimate rather than a meter-certified energy value.
- Timestamps are normalized to UTC for comparisons and displayed in PST
  (a fixed UTC-8 offset), as the assignment requires, including dates that
  fall in daylight-saving time.
- “Past hour,” “past week,” and “past month” use rolling windows of one hour,
  seven days, and 30 days.

The electricity response reports each house's estimated kWh, the device names
used in each total, which house used more, and the difference when both houses
have readings.
