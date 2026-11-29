"""Shared query definitions for the Assignment 8 TCP client and server."""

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
