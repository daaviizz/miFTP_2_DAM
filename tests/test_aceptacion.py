import contextlib
import hashlib
import io
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cliente
from cliente import DestinationExistsError, download_file, request_file_list
from protocolo import ConnectionClosed, encode_control, recv_control, send_control
from servidor import HOST


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOCKET_TIMEOUT_SECONDS = 3
STARTUP_TIMEOUT_SECONDS = 5


def _available_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, 0))
        return listener.getsockname()[1]


def _wait_for_server(process, port):
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("El proceso servidor terminó durante el inicio.")
        try:
            with socket.create_connection(
                (HOST, port), timeout=0.2
            ):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError("El servidor no empezó a escuchar a tiempo.")


def _wait_for_ready_file(process, ready_file):
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("El proceso servidor terminó durante el inicio.")
        if ready_file.exists():
            return
        time.sleep(0.05)
    raise AssertionError("El servidor auxiliar no anunció que estaba listo.")


def _start_project_server(root):
    port = _available_port()
    script = (
        "import sys; "
        f"sys.path.insert(0, {str(PROJECT_ROOT)!r}); "
        "from pathlib import Path; "
        "from servidor import serve_forever; "
        f"serve_forever({port}, Path({str(root)!r}))"
    )
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", script],
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_server(process, port)
    except Exception:
        _stop_process(process)
        raise
    return process, port


def _stop_process(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=STARTUP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=STARTUP_TIMEOUT_SECONDS)


def _create_fixtures(root):
    root.mkdir()
    files = {
        "archivo con espacios.txt": b"MiniFTP: archivo de texto con espacios.\n",
        "archivo_vacio.bin": b"",
        "contenido binario.bin": bytes(range(256)) * 37 + b"\x00\xff",
        "texto.txt": b"Archivo de texto para comprobar SHA-256.\n",
    }
    for name, content in files.items():
        (root / name).write_bytes(content)
    return files


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as file_obj:
        while True:
            block = file_obj.read(8192)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


class MiniFTPAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.server_files = self.base_dir / "servidor_archivos"
        self.files = _create_fixtures(self.server_files)
        self.downloads = self.base_dir / "descargas"
        self.downloads.mkdir()
        self.server_process = None

    def tearDown(self):
        if self.server_process is not None:
            _stop_process(self.server_process)
        self.temp_dir.cleanup()

    def _start_server(self):
        self.server_process, port = _start_project_server(self.server_files)
        return port

    def test_connection_listing_and_sha256_for_all_file_types(self):
        port = self._start_server()
        with socket.create_connection(
            (HOST, port), timeout=SOCKET_TIMEOUT_SECONDS
        ) as connection:
            connection.settimeout(SOCKET_TIMEOUT_SECONDS)
            entries = request_file_list(connection)
            listed_names = {entry["name"] for entry in entries}
            self.assertEqual(listed_names, set(self.files))

            for entry in entries:
                with self.subTest(name=entry["name"]):
                    destination = download_file(
                        connection, entry, download_dir=self.downloads
                    )
                    source = self.server_files / entry["name"]
                    self.assertEqual(_sha256(source), _sha256(destination))
                    self.assertEqual(
                        destination.stat().st_size, source.stat().st_size
                    )

    def test_nonexistent_id_and_path_traversal_are_rejected(self):
        port = self._start_server()
        with socket.create_connection(
            (HOST, port), timeout=SOCKET_TIMEOUT_SECONDS
        ) as connection:
            connection.settimeout(SOCKET_TIMEOUT_SECONDS)
            listed = request_file_list(connection)
            self.assertTrue(listed)

            send_control(connection, {"op": "GET", "id": 999999})
            missing_response = recv_control(connection)
            self.assertEqual(missing_response["type"], "ERROR")
            self.assertEqual(missing_response["code"], "INVALID_ID")

            outside = self.base_dir / "secreto.txt"
            outside.write_bytes(b"contenido que no debe servirse")
            send_control(
                connection,
                {"op": "GET", "id": "../secreto.txt"},
            )
            traversal_response = recv_control(connection)
            self.assertEqual(traversal_response["type"], "ERROR")
            self.assertEqual(traversal_response["code"], "INVALID_ID")
            self.assertFalse((self.downloads / outside.name).exists())

    def test_external_symlink_is_not_listed_or_downloadable(self):
        outside = self.base_dir / "privado.txt"
        outside.write_bytes(b"no se debe transferir")
        link = self.server_files / "enlace-externo.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(
                f"El sistema no permite crear enlaces simbólicos: {exc}"
            )

        port = self._start_server()
        with socket.create_connection(
            (HOST, port), timeout=SOCKET_TIMEOUT_SECONDS
        ) as connection:
            connection.settimeout(SOCKET_TIMEOUT_SECONDS)
            entries = request_file_list(connection)
            self.assertNotIn(link.name, {entry["name"] for entry in entries})

            send_control(connection, {"op": "GET", "id": 999999})
            response = recv_control(connection)
            self.assertEqual(response["type"], "ERROR")
            self.assertEqual(response["code"], "INVALID_ID")

    def test_client_reports_server_unavailable(self):
        port = _available_port()
        output = io.StringIO()
        with patch.object(cliente, "DOWNLOAD_DIR", self.downloads):
            with contextlib.redirect_stdout(output):
                result = cliente.run_client(port)

        self.assertEqual(result, 1)
        self.assertIn("No se pudo completar la operación", output.getvalue())

    def test_existing_local_file_is_not_overwritten_without_confirmation(self):
        port = self._start_server()
        existing_name = "texto.txt"
        existing_path = self.downloads / existing_name
        existing_path.write_bytes(b"contenido local que debe conservarse")
        original_hash = _sha256(existing_path)
        output = io.StringIO()

        with patch.object(cliente, "DOWNLOAD_DIR", self.downloads):
            with patch("builtins.input", side_effect=["4", "n"]):
                with contextlib.redirect_stdout(output):
                    result = cliente.run_client(port)

        self.assertEqual(result, 0)
        self.assertEqual(_sha256(existing_path), original_hash)
        self.assertIn("Descarga cancelada", output.getvalue())

    def test_download_api_rejects_existing_file_without_overwrite(self):
        port = self._start_server()
        with socket.create_connection(
            (HOST, port), timeout=SOCKET_TIMEOUT_SECONDS
        ) as connection:
            connection.settimeout(SOCKET_TIMEOUT_SECONDS)
            entries = request_file_list(connection)
            entry = next(item for item in entries if item["name"] == "texto.txt")
            destination = self.downloads / "texto.txt"
            destination.write_bytes(b"original")
            original_hash = _sha256(destination)

            with self.assertRaises(DestinationExistsError):
                download_file(connection, entry, self.downloads)

            self.assertEqual(_sha256(destination), original_hash)
            self.assertEqual(list(self.downloads.iterdir()), [destination])

    def test_interrupted_transfer_does_not_leave_a_download(self):
        port = _available_port()
        ready_file = self.base_dir / "fake-server-ready"
        fake_server = (
            "import socket, sys; "
            f"sys.path.insert(0, {str(PROJECT_ROOT)!r}); "
            "from protocolo import recv_control, send_control; "
            f"listener=socket.socket(); listener.bind(({HOST!r}, {port})); "
            "listener.settimeout(3); listener.listen(1); "
            f"open({str(ready_file)!r}, 'w').close(); "
            "conn, _=listener.accept(); conn.settimeout(3); "
            "request=recv_control(conn); "
            "send_control(conn, {'type':'GET_START','id':1,"
            "'name':'interrumpido.bin','size':128}); "
            "conn.sendall(b'partial'); conn.close(); listener.close()"
        )
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", fake_server],
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_ready_file(process, ready_file)
            with socket.create_connection(
                (HOST, port), timeout=SOCKET_TIMEOUT_SECONDS
            ) as connection:
                connection.settimeout(SOCKET_TIMEOUT_SECONDS)
                entry = {"id": 1, "name": "interrumpido.bin", "size": 128}
                with self.assertRaises(ConnectionClosed):
                    download_file(connection, entry, self.downloads)
            self.assertEqual(list(self.downloads.iterdir()), [])
        finally:
            _stop_process(process)


if __name__ == "__main__":
    unittest.main()
