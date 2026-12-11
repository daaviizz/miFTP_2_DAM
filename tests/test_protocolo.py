import struct
import unittest

from protocolo import (
    MAX_CONTROL_SIZE,
    ConnectionClosed,
    ProtocolError,
    encode_control,
    recv_control,
    recv_exact,
    send_control,
)


class MemorySocket:
    def __init__(self, incoming=b"", max_chunk=4096):
        self.incoming = bytearray(incoming)
        self.max_chunk = max_chunk
        self.sent = bytearray()

    def recv(self, size):
        count = min(size, self.max_chunk, len(self.incoming))
        chunk = bytes(self.incoming[:count])
        del self.incoming[:count]
        return chunk

    def sendall(self, data):
        self.sent.extend(data)


class ProtocolTests(unittest.TestCase):
    def test_control_message_survives_fragmented_reads(self):
        message = {"op": "GET", "id": 2, "name": "archivo con espacios.txt"}
        sock = MemorySocket(encode_control(message), max_chunk=1)

        self.assertEqual(recv_control(sock), message)

    def test_send_control_uses_four_byte_network_order_length(self):
        sock = MemorySocket()
        message = {"op": "LIST"}

        send_control(sock, message)

        self.assertEqual(struct.unpack("!I", sock.sent[:4])[0], len(sock.sent) - 4)
        self.assertEqual(recv_control(MemorySocket(sock.sent)), message)

    def test_control_frame_over_limit_is_rejected(self):
        sock = MemorySocket(struct.pack("!I", MAX_CONTROL_SIZE + 1))

        with self.assertRaises(ProtocolError):
            recv_control(sock)

    def test_truncated_payload_raises_connection_closed(self):
        sock = MemorySocket(b"\x00\x00\x00\x04ab", max_chunk=1)

        with self.assertRaises(ConnectionClosed):
            recv_control(sock)

    def test_recv_exact_handles_binary_and_zero_length(self):
        payload = b"\x00\xff\n\x80"
        sock = MemorySocket(payload, max_chunk=2)

        self.assertEqual(recv_exact(sock, len(payload)), payload)
        self.assertEqual(recv_exact(sock, 0), b"")


if __name__ == "__main__":
    unittest.main()
