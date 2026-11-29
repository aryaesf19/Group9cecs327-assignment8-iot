import socket

from config import AppConfig
from db_source import DatabaseSourceError
from query_protocol import INVALID_QUERY_MESSAGE, get_query_id, send_message
from query_service import QueryService, QueryServiceError


def get_port():
    while True:
        try:
            port = int(input("Enter the port number for the server: "))

            if 1 <= port <= 65535:
                return port

            print("Please enter a port between 1 and 65535.")

        except ValueError:
            print("The port must be a number.")


def process_query(query_id, service=None):
    """Route a valid query to the database-backed query service."""
    try:
        if service is None:
            service = QueryService.from_config(AppConfig.from_environment())

        handlers = {
            "moisture": service.moisture_query,
            "water": service.water_query,
            "electricity": service.electricity_query,
        }
        return handlers[query_id]()

    except (DatabaseSourceError, QueryServiceError, ValueError) as error:
        return f"The query was accepted, but it cannot run yet: {error}"


def handle_request(message):
    """Return a response and whether the connection should close."""
    cleaned_message = message.strip()

    if cleaned_message.casefold() == "quit":
        return "Goodbye.", True

    query_id = get_query_id(cleaned_message)

    if query_id is None:
        return INVALID_QUERY_MESSAGE, False

    return process_query(query_id), False


def start_server():
    port = get_port()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket:
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind(("", port))
        server_socket.listen(5)
        # On Windows, a blocking accept() ignores Ctrl+C. Waking up once per
        # second lets the KeyboardInterrupt stop the server promptly.
        server_socket.settimeout(1.0)

        print(f"Server is listening on port {port}.")
        print("Waiting for a client connection... (press Ctrl+C to stop)")

        while True:
            try:
                client_socket, client_address = server_socket.accept()
            except socket.timeout:
                continue

            client_socket.settimeout(None)
            print(f"Client connected from {client_address}")

            with client_socket:
                while True:
                    data = client_socket.recv(4096)

                    if not data:
                        break

                    message = data.decode("utf-8")
                    print(f"Received: {message}")

                    response, should_close = handle_request(message)
                    send_message(client_socket, response)

                    if should_close:
                        break

            print("Client disconnected.")
            print("Waiting for another client...")


if __name__ == "__main__":
    try:
        start_server()
    except KeyboardInterrupt:
        print("\nServer stopped.")
