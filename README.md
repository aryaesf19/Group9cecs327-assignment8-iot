# Assignment 8 Phase 1

This folder contains the work that can be completed before the second house is
available.

## Current files

- `client.py`: TCP client with the three Assignment 8 query whitelist.
- `server.py`: TCP server with query routing.
- `query_protocol.py`: shared query definitions and validation.
- `config.py`: environment-based database and replication configuration.
- `db_source.py`: DataNiz/Neon reading and metadata access.
- `query_service.py`: local and forward-only distributed query calculations.
- `.env.example`: configuration template; it contains no credentials.

## Local-only configuration

Copy `.env.example` to `.env` and place only your own Neon URL in
`LOCAL_DATABASE_URL`. Keep the peer fields blank until sharing is configured.

Install dependencies:

```bash
pip install -r requirements.txt
```

Run the server:

```bash
python server.py
```

Run the client in another terminal:

```bash
python client.py
```

## Important assumptions currently isolated in configuration

- The Assignment 7 DataNiz readings table is `sensor_data_virtual`.
- Moisture values are treated as percent relative humidity.
- Water readings are treated as L/min and converted to gallons using a
  configurable 60-minute cycle assumption. This must be confirmed by the team
  before the final submission because DataNiz does not provide an explicit
  dishwasher cycle identifier in the Assignment 7 payload.
- Ammeter readings are treated as amps and integrated using a configurable
  120-volt assumption to estimate kWh.
- Timestamps are converted to `America/Los_Angeles` for displayed output.

## Forward-only replication design

After sharing is enabled, configure:

- `PEER_DATABASE_URL`
- `SHARING_START_TIME` in ISO-8601 format
- `PEER_DEVICE_IDS` with the teammate device IDs from DataNiz metadata

For a peer-house query, the service uses:

1. The teammate database for peer readings before sharing began.
2. Shared peer readings in the local database for timestamps at or after the
   sharing start time.

This avoids manually merging all raw data into one centralized database and
prevents duplicate counting.
