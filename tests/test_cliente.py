import tempfile
import unittest
from pathlib import Path

from cliente import (
    ClientError,
    DestinationExistsError,
    download_file,
    request_file_list,
)
from protocolo import ConnectionClosed, encode_control, recv_control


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


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.download_dir = Path(self.temp_dir.name) / "descargas"
        self.download_dir.mkdir()
        self.entry = {"id": 2, "name": "archivo con espacios.bin", "size": 5}

    def tearDown(self):
        self.temp_dir.cleanup()

    def _download_socket(self, content=b"\x00\xffabc", size=5, done=True):
        messages = [
            encode_control(
                {
                    "type": "GET_START",
                    "id": self.entry["id"],
                    "name": self.entry["name"],
                    "size": size,
                }
            ),
            content,
        ]
        if done:
            messages.append(
                encode_control({"type": "DONE", "id": self.entry["id"]})
            )
        return MemorySocket(b"".join(messages), max_chunk=2)

    def test_download_writes_binary_content_and_sends_get(self):
        sock = self._download_socket()

        destination = download_file(sock, self.entry, self.download_dir)

        self.assertEqual(destination.read_bytes(), b"\x00\xffabc")
        request = recv_control(MemorySocket(sock.sent))
        self.assertEqual(request, {"op": "GET", "id": 2})
        self.assertEqual(list(self.download_dir.iterdir()), [destination])

    def test_empty_file_is_published_after_done(self):
        entry = {"id": 1, "name": "vacio.txt", "size": 0}
        sock = MemorySocket(
            encode_control(
                {"type": "GET_START", "id": 1, "name": "vacio.txt", "size": 0}
            )
            + encode_control({"type": "DONE", "id": 1})
        )

        destination = download_file(sock, entry, self.download_dir)

        self.assertEqual(destination.read_bytes(), b"")

    def test_existing_file_is_not_overwritten_without_authorization(self):
        destination = self.download_dir / self.entry["name"]
        destination.write_bytes(b"original")
        sock = self._download_socket()

        with self.assertRaises(DestinationExistsError):
            download_file(sock, self.entry, self.download_dir)

        self.assertEqual(destination.read_bytes(), b"original")
        self.assertEqual(sock.sent, b"")

    def test_authorized_overwrite_replaces_only_after_complete_transfer(self):
        destination = self.download_dir / self.entry["name"]
        destination.write_bytes(b"original")
        sock = self._download_socket()

        download_file(sock, self.entry, self.download_dir, overwrite=True)

        self.assertEqual(destination.read_bytes(), b"\x00\xffabc")
        self.assertEqual(list(self.download_dir.iterdir()), [destination])

    def test_interrupted_transfer_leaves_no_partial_or_valid_file(self):
        destination = self.download_dir / self.entry["name"]
        sock = self._download_socket(content=b"\x00\xff", size=5, done=False)

        with self.assertRaises(ConnectionClosed):
            download_file(sock, self.entry, self.download_dir)

        self.assertFalse(destination.exists())
        self.assertEqual(list(self.download_dir.iterdir()), [])

    def test_unsafe_server_filename_is_rejected_before_request(self):
        entry = {"id": 1, "name": "..\\outside.txt", "size": 0}
        sock = self._download_socket()

        with self.assertRaises(ClientError):
            download_file(sock, entry, self.download_dir)

        self.assertEqual(sock.sent, b"")

    def test_list_response_is_validated_and_names_with_spaces_are_preserved(self):
        sock = MemorySocket(
            encode_control(
                {
                    "type": "LIST_OK",
                    "files": [
                        {"id": 1, "name": "archivo con espacios.txt", "size": 4}
                    ],
                }
            )
        )

        files = request_file_list(sock)

        self.assertEqual(files[0]["name"], "archivo con espacios.txt")
        self.assertEqual(recv_control(MemorySocket(sock.sent)), {"op": "LIST"})


if __name__ == "__main__":
    unittest.main()
