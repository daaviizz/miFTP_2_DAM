import contextlib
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
from servidor import HOST


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def find_available_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


class IntegrationTests(unittest.TestCase):
    def test_client_downloads_fixture_from_local_server(self):
        port = find_available_port()
        server = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(PROJECT_ROOT / "servidor.py"),
                "--port",
                str(port),
            ],
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 5
            while True:
                if server.poll() is not None:
                    self.fail("El servidor terminó antes de aceptar conexiones.")
                try:
                    with socket.create_connection((HOST, port), timeout=0.1):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        self.fail("El servidor no empezó a escuchar a tiempo.")
                    time.sleep(0.05)

            with tempfile.TemporaryDirectory() as temp_dir:
                downloads = Path(temp_dir) / "descargas"
                output = io.StringIO()
                with patch.object(cliente, "DOWNLOAD_DIR", downloads):
                    with patch("builtins.input", return_value="1"):
                        with contextlib.redirect_stdout(output):
                            result = cliente.run_client(port)

                self.assertEqual(result, 0, output.getvalue())
                destination = downloads / "archivo con espacios.txt"
                self.assertEqual(
                    destination.read_bytes(),
                    (PROJECT_ROOT / "servidor_archivos" / "archivo con espacios.txt").read_bytes(),
                )
                self.assertIn("Descarga completada", output.getvalue())
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
