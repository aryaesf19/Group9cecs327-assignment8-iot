import socket
import threading
import unittest
from unittest.mock import patch

from query_protocol import (
    INVALID_QUERY_MESSAGE,
    SUPPORTED_QUERIES,
    receive_message,
    send_message,
)
from server import handle_request


class QueryProtocolTests(unittest.TestCase):
    def test_length_prefixed_protocol_transfers_long_utf8_response(self):
        response = "Kitchen refrigerator use: 12.34 kWh. " + ("sensor-α " * 12000)
        sender, receiver = socket.socketpair()
        sender.settimeout(5)
        receiver.settimeout(5)
        sender_thread = threading.Thread(
            target=send_message,
            args=(sender, response),
        )

        try:
            sender_thread.start()
            self.assertEqual(receive_message(receiver), response)
            sender_thread.join(timeout=5)
            self.assertFalse(sender_thread.is_alive(), "sender did not finish")
        finally:
            sender.close()
            receiver.close()

    def test_unsupported_question_gets_friendly_response_and_keeps_connection(self):
        response, should_close = handle_request("How many lights are on?")

        self.assertEqual(response, INVALID_QUERY_MESSAGE)
        self.assertFalse(should_close)

    def test_supported_question_is_routed_to_query_service(self):
        with patch("server.process_query", return_value="query answer") as process:
            response, should_close = handle_request(SUPPORTED_QUERIES["electricity"])

        self.assertEqual(response, "query answer")
        self.assertFalse(should_close)
        process.assert_called_once_with("electricity")

    def test_quit_returns_goodbye_and_closes_connection(self):
        response, should_close = handle_request("quit")

        self.assertEqual(response, "Goodbye.")
        self.assertTrue(should_close)


if __name__ == "__main__":
    unittest.main()
