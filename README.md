# CECS 327 Assignment 8: Distributed IoT Query System

This project extends the Assignment 6 TCP client/server and Assignment 7
PostgreSQL database. Two teammates represent separate houses, each with a
DataNiz account, virtual devices, and an independent database. The server
answers the three supported queries while preserving device ownership and
handling DataNiz's forward-only sharing behavior.

## Files

- `client.py`, `server.py`, `query_protocol.py`: TCP client, server, and the
  exact supported-query whitelist.
- `config.py`: environment configuration and validation of table names.
- `db_source.py`: PostgreSQL reads, timestamp normalization, and conversion of
  DataNiz records into `Reading` objects.
- `device_registry.py`: maps DataNiz device IDs and ID aliases to device name,
  type, owning house, and source database.
- `query_service.py`: distributed retrieval, completeness handling, query
  calculations, and formatted results.
- `units.py`: liter/gallon conversion, water-per-cycle estimate, current-to-kWh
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

If the peer database, sharing start time, or peer device IDs are not configured,
the service reports that the answer is local-only or that the query cannot run
completely. It does not claim that the local database contains a complete team
answer.

## Metadata and calculations

The server reads `sensor_data_metadata` and normalizes common DataNiz field
names, including `parent_asset_uid`, `device_id`, `asset_uid`, and their
camel-case forms. The registry associates each ID with a device name and type;
house and database ownership come from the database source. The registry uses
a Python dictionary for constant-time average ID lookups. If the metadata
does not expose a type, the registry infers common types from names such as
`fridge`, `dishwasher`, and `ammeter`. If the metadata table has no matching
device row, the reader can also infer common appliance names from the DataNiz
`topic` and `board_name` fields in the reading payload. Query responses list
the contributing device names.

- Moisture/humidity readings are averaged and displayed as percent relative
  humidity (`% RH`).
- Dishwasher flow is assumed to be liters per minute. The average observed
  flow is multiplied by `WATER_CYCLE_MINUTES`, then converted to U.S. gallons.
  The default 60-minute duration is an estimate, not a cycle boundary detected
  from DataNiz. Confirm it against the sensor setup and document this limitation.
- Ammeter readings are assumed to be amps. Adjacent readings for each device
  are integrated using the trapezoidal rule: average current × voltage × elapsed
  hours ÷ 1000. The default voltage is 120 V and power factor is assumed to be
  1.0, so kWh is an estimate rather than a meter-certified energy value.
- Timestamps are normalized to UTC for comparisons and formatted in
  `America/Los_Angeles` time. The abbreviation is PST or PDT depending on the
  date's daylight-saving rules.
- “Past hour,” “past week,” and “past month” use rolling windows of one hour,
  seven days, and 30 days.

The electricity response reports each house's estimated kWh, the device names
used in each total, which house used more, and the difference when both houses
have readings.
