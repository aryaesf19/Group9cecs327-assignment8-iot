"""Shared query definitions for the Assignment 8 TCP client and server."""

import struct

SUPPORTED_QUERIES = {
    "moisture": (
        "What is the average moisture inside our kitchen fridges in the past hours, "
        "week and month?"
    ),
    "water": (
        "What is the average water consumption per cycle across our smart dishwashers "
        "in the past hour, week and month?"
    ),
    "electricity": (
        "Which house consumed more electricity in the past 24 hours, and by how much?"
    ),
}

INVALID_QUERY_MESSAGE = (
    "Sorry, this query cannot be processed. Please try one of the supported queries."
)


def normalize_query(message):
    """Normalize harmless differences in capitalization and whitespace."""
    return " ".join(message.strip().casefold().split())


_QUERY_LOOKUP = {
    normalize_query(query): query_id
    for query_id, query in SUPPORTED_QUERIES.items()
}


def get_query_id(message):
    """Return the supported query ID, or None when the input is unsupported."""
    return _QUERY_LOOKUP.get(normalize_query(message))


def supported_query_list():
    return list(SUPPORTED_QUERIES.values())


# Server responses are sent as a 4-byte big-endian length followed by the
# UTF-8 text. A single recv() call may return only part of a long response,
# so the length tells the client exactly how many bytes to wait for.
_LENGTH_HEADER = struct.Struct("!I")


def _receive_exact(sock, size):
    data = bytearray()

    while len(data) < size:
        chunk = sock.recv(size - len(data))

        if not chunk:
            return None

        data.extend(chunk)

    return bytes(data)


def send_message(sock, text):
    """Send one length-prefixed text message."""
    payload = text.encode("utf-8")
    sock.sendall(_LENGTH_HEADER.pack(len(payload)) + payload)


def receive_message(sock):
    """Receive one length-prefixed text message, or None if the peer closed."""
    header = _receive_exact(sock, _LENGTH_HEADER.size)

    if header is None:
        return None

    (length,) = _LENGTH_HEADER.unpack(header)
    payload = _receive_exact(sock, length)

    if payload is None:
        return None

    return payload.decode("utf-8")
