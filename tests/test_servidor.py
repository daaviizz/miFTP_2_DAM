import struct
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import servidor
from protocolo import MAX_CONTROL_SIZE, ProtocolError, encode_control, recv_control, recv_exact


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


def decode_control_from_buffer(buffer):
    sock = MemorySocket(buffer)
    message = recv_control(sock)
    consumed = len(buffer) - len(sock.incoming)
    return message, buffer[consumed:]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name) / "servidor_archivos"
        self.root.mkdir()
        (self.root / "archivo con espacios.txt").write_bytes(b"texto con espacios")
        (self.root / "archivo_vacio.txt").write_bytes(b"")
        (self.root / "muestra.bin").write_bytes(b"\x00\xff\x10\r\n")

    def tearDown(self):
        self.temp_dir.cleanup()

    def _run_requests(self, requests, max_chunk=4096):
        incoming = b"".join(encode_control(request) for request in requests)
        conn = MemorySocket(incoming, max_chunk=max_chunk)
        servidor.handle_client(conn, self.root)
        return bytes(conn.sent)

    def test_lists_and_transfers_binary_and_empty_files(self):
        response = self._run_requests(
            [
                {"op": "LIST"},
                {"op": "GET", "id": 3},
                {"op": "GET", "id": 2},
            ],
            max_chunk=2,
        )
        listing, response = decode_control_from_buffer(response)
        self.assertEqual(listing["type"], "LIST_OK")
        names = [entry["name"] for entry in listing["files"]]
        self.assertEqual(
            names,
            ["archivo con espacios.txt", "archivo_vacio.txt", "muestra.bin"],
        )

        start, response = decode_control_from_buffer(response)
        self.assertEqual(start["type"], "GET_START")
        self.assertEqual(start["name"], "muestra.bin")
        payload, response = response[: start["size"]], response[start["size"] :]
        self.assertEqual(payload, b"\x00\xff\x10\r\n")
        done, response = decode_control_from_buffer(response)
        self.assertEqual(done["type"], "DONE")

        empty_start, response = decode_control_from_buffer(response)
        self.assertEqual(empty_start["name"], "archivo_vacio.txt")
        self.assertEqual(empty_start["size"], 0)
        empty_done, response = decode_control_from_buffer(response)
        self.assertEqual(empty_done["type"], "DONE")
        self.assertEqual(response, b"")

    def test_get_rejects_path_instead_of_a_list_identifier(self):
        response = self._run_requests(
            [{"op": "LIST"}, {"op": "GET", "id": "../outside.txt"}]
        )
        listing, response = decode_control_from_buffer(response)
        error, response = decode_control_from_buffer(response)

        self.assertEqual(listing["type"], "LIST_OK")
        self.assertEqual(error["type"], "ERROR")
        self.assertEqual(error["code"], "INVALID_ID")
        self.assertEqual(response, b"")

    def test_get_rejects_unknown_numeric_identifier(self):
        response = self._run_requests([{"op": "GET", "id": 1}])
        error, response = decode_control_from_buffer(response)

        self.assertEqual(error["code"], "INVALID_ID")
        self.assertEqual(response, b"")

    def test_oversized_file_is_listed_but_not_transferred(self):
        with patch.object(servidor, "MAX_FILE_SIZE", 1):
            response = self._run_requests([{"op": "LIST"}, {"op": "GET", "id": 1}])

        listing, response = decode_control_from_buffer(response)
        error, response = decode_control_from_buffer(response)
        self.assertEqual(listing["type"], "LIST_OK")
        self.assertEqual(error["code"], "FILE_TOO_LARGE")
        self.assertEqual(response, b"")

    def test_invalid_control_frame_gets_bad_request(self):
        conn = MemorySocket(struct.pack("!I", MAX_CONTROL_SIZE + 1))

        servidor.handle_client(conn, self.root)

        error = recv_control(MemorySocket(conn.sent))
        self.assertEqual(error["code"], "BAD_REQUEST")

    def test_symlink_to_outside_directory_is_not_listed(self):
        outside = Path(self.temp_dir.name) / "outside.txt"
        outside.write_text("not served", encoding="utf-8")
        link = self.root / "outside-link.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"El sistema no permite crear enlaces simbólicos: {exc}")

        names = [entry["name"] for entry in servidor.list_files(self.root)]
        self.assertNotIn(link.name, names)

    def test_reparse_point_metadata_is_not_listed_or_opened(self):
        candidate = self.root / "reparse-point.txt"
        candidate.write_text("must not be served", encoding="utf-8")
        original_lstat = Path.lstat

        def reparse_lstat(path):
            if path == candidate:
                return SimpleNamespace(
                    st_mode=stat.S_IFREG,
                    st_file_attributes=0x400,
                    st_size=18,
                )
            return original_lstat(path)

        with patch.object(Path, "lstat", autospec=True, side_effect=reparse_lstat):
            names = [entry["name"] for entry in servidor.list_files(self.root)]
            self.assertNotIn(candidate.name, names)
            with self.assertRaises(servidor.UnsafeFileError):
                servidor._open_authorized_file(self.root, candidate.name)

    def test_control_response_too_large_returns_error(self):
        many_files = self.root
        for index in range(500):
            (many_files / ("f%04d_" % index + "x" * 100 + ".txt")).touch()

        conn = MemorySocket(encode_control({"op": "LIST"}))
        servidor.handle_client(conn, self.root)

        error = recv_control(MemorySocket(conn.sent))
        self.assertEqual(error["type"], "ERROR")
        self.assertEqual(error["code"], "LIST_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
