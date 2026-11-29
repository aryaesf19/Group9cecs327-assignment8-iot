import ipaddress
import socket

from query_protocol import (
    INVALID_QUERY_MESSAGE,
    SUPPORTED_QUERIES,
    get_query_id,
)


RESPONSE_TIMEOUT_SECONDS = 120


def get_server_ip():
    while True:
        server_ip = input("Enter the server IP address: ").strip()

        try:
            address = ipaddress.ip_address(server_ip)

            if address.version == 4:
                return server_ip

            print("Please enter an IPv4 address.")

        except ValueError:
            print("That is not a valid IP address.")


def get_port():
    while True:
        try:
            port = int(input("Enter the server port number: "))

            if 1 <= port <= 65535:
                return port

            print("Please enter a port between 1 and 65535.")

        except ValueError:
            print("The port must be a number.")


def receive_response(client_socket):
    """Receive one server response.

    Assignment 8 responses are short text results. The loop allows responses
    larger than the original 1,024-byte Assignment 6 buffer.
    """
    chunks = []

    while True:
        chunk = client_socket.recv(4096)

        if not chunk:
            break

        chunks.append(chunk)

        if len(chunk) < 4096:
            break

    return b"".join(chunks).decode("utf-8")


def start_client():
    server_ip = get_server_ip()
    port = get_port()

    try:
        with socket.create_connection((server_ip, port), timeout=10) as client_socket:
            # Connecting should be quick, but a distributed query can read two
            # cloud databases, so allow more time for each response.
            client_socket.settimeout(RESPONSE_TIMEOUT_SECONDS)
            print("Connected to the server.")
            print("Enter one of the supported Assignment 8 queries:")
            for query in SUPPORTED_QUERIES.values():
                print(f"- {query}")
            print("Type 'quit' to close the connection.")

            while True:
                message = input("Query: ").strip()

                if not message:
                    print("The query cannot be empty.")
                    continue

                if message.casefold() == "quit":
                    client_socket.sendall(b"quit")
                    response = receive_response(client_socket)
                    print("Server response:", response)
                    break

                if get_query_id(message) is None:
                    print(INVALID_QUERY_MESSAGE)
                    continue

                client_socket.sendall(message.encode("utf-8"))
                response = receive_response(client_socket)

                if not response:
                    print("The server disconnected.")
                    break

                print("Server response:", response)

    except ConnectionRefusedError:
        print("The server refused the connection.")

    except socket.timeout:
        print(
            "The server did not respond in time. Check that the server is "
            "running and that its databases are reachable."
        )

    except OSError as error:
        print("Network error:", error)


if __name__ == "__main__":
    start_client()
