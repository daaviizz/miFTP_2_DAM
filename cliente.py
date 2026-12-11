"""Cliente interactivo de MiniFTP."""

import argparse
import os
import socket
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Dict, List, Optional

from protocolo import (
    CHUNK_SIZE,
    MAX_FILE_SIZE,
    ConnectionClosed,
    ProtocolError,
    recv_control,
    recv_exact,
    send_control,
)
from servidor import DEFAULT_PORT, HOST


CLIENT_TIMEOUT_SECONDS = 30
DOWNLOAD_DIR = Path(__file__).resolve().parent / "descargas"


class ClientError(Exception):
    """Error que puede comunicarse de forma comprensible al usuario."""


class ServerError(ClientError):
    """El servidor respondió con un mensaje de error."""


class DestinationExistsError(ClientError):
    """El destino ya existe y no se autorizó reemplazarlo."""


def validate_filename(name: object) -> str:
    """Valida que un nombre recibido no pueda convertirse en una ruta."""
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ClientError("El servidor envió un nombre de archivo no válido.")
    if (
        Path(name).name != name
        or PureWindowsPath(name).name != name
        or PureWindowsPath(name).drive
        or any(character in name for character in '<>:"/\\|?*')
        or any(ord(character) < 32 for character in name)
        or name.endswith((" ", "."))
    ):
        raise ClientError("El servidor envió un nombre de archivo no seguro.")
    return name


def _ensure_download_dir(download_dir: Path) -> Path:
    download_dir.mkdir(parents=True, exist_ok=True)
    if download_dir.is_symlink() or not download_dir.is_dir():
        raise ClientError("El directorio de descargas no es un directorio seguro.")
    resolved = download_dir.resolve(strict=True)
    if resolved != download_dir.absolute():
        raise ClientError("El directorio de descargas no puede ser un enlace.")
    return resolved


def _receive_response(sock: socket.socket) -> Dict[str, object]:
    response = recv_control(sock)
    if response.get("type") == "ERROR":
        code = response.get("code", "UNKNOWN_ERROR")
        message = response.get("message", "El servidor ha rechazado la solicitud.")
        raise ServerError(f"{code}: {message}")
    return response


def request_file_list(sock: socket.socket) -> List[Dict[str, object]]:
    send_control(sock, {"op": "LIST"})
    response = _receive_response(sock)
    if response.get("type") != "LIST_OK" or not isinstance(response.get("files"), list):
        raise ProtocolError("El servidor devolvió una respuesta LIST no válida.")

    files: List[Dict[str, object]] = []
    seen_ids = set()
    for entry in response["files"]:
        if not isinstance(entry, dict):
            raise ProtocolError("El listado contiene una entrada no válida.")
        file_id = entry.get("id")
        name = entry.get("name")
        size = entry.get("size")
        if (
            type(file_id) is not int
            or file_id < 1
            or file_id in seen_ids
            or type(size) is not int
            or size < 0
        ):
            raise ProtocolError("El listado contiene metadatos no válidos.")
        validate_filename(name)
        seen_ids.add(file_id)
        files.append({"id": file_id, "name": name, "size": size})
    return files


def destination_exists(path: Path) -> bool:
    """Incluye enlaces simbólicos rotos al comprobar colisiones."""
    return os.path.lexists(str(path))


def download_file(
    sock: socket.socket,
    entry: Dict[str, object],
    download_dir: Path = DOWNLOAD_DIR,
    overwrite: bool = False,
) -> Path:
    """Descarga por bloques y publica el archivo solo tras validar DONE."""
    file_id = entry.get("id")
    name = validate_filename(entry.get("name"))
    if type(file_id) is not int or file_id < 1:
        raise ClientError("El identificador seleccionado no es válido.")

    resolved_dir = _ensure_download_dir(download_dir)
    destination = resolved_dir / name
    if destination_exists(destination) and not overwrite:
        raise DestinationExistsError(
            f"Ya existe {name}; la descarga no lo ha sobrescrito."
        )

    send_control(sock, {"op": "GET", "id": file_id})
    response = _receive_response(sock)
    if response.get("type") != "GET_START":
        raise ProtocolError("El servidor no inició la transferencia.")

    size = response.get("size")
    if (
        response.get("id") != file_id
        or response.get("name") != name
        or type(size) is not int
        or size < 0
        or size > MAX_FILE_SIZE
    ):
        raise ProtocolError("Los metadatos de transferencia no son válidos.")

    temp_path: Optional[Path] = None
    try:
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".miniftp-",
            suffix=".part",
            dir=str(resolved_dir),
        )
        temp_path = Path(temp_name)
        with os.fdopen(descriptor, "wb") as output:
            remaining = size
            while remaining:
                chunk = recv_exact(sock, min(CHUNK_SIZE, remaining))
                output.write(chunk)
                remaining -= len(chunk)
            output.flush()
            os.fsync(output.fileno())

        done = _receive_response(sock)
        if done.get("type") != "DONE" or done.get("id") != file_id:
            raise ProtocolError("La transferencia no terminó correctamente.")

        if overwrite:
            os.replace(str(temp_path), str(destination))
        elif os.name == "nt":
            try:
                os.rename(str(temp_path), str(destination))
            except FileExistsError as exc:
                raise DestinationExistsError(
                    f"Ya existe {name}; la descarga no lo ha sobrescrito."
                ) from exc
        else:
            try:
                os.link(str(temp_path), str(destination))
            except FileExistsError as exc:
                raise DestinationExistsError(
                    f"Ya existe {name}; la descarga no lo ha sobrescrito."
                ) from exc
            temp_path.unlink()
        return destination
    finally:
        if temp_path is not None and os.path.lexists(str(temp_path)):
            temp_path.unlink()


def _confirm_overwrite(name: str) -> bool:
    answer = input(
        f"Ya existe «{name}». ¿Quieres sobrescribirlo? [s/N]: "
    ).strip().casefold()
    return answer in {"s", "si", "sí", "y", "yes"}


def run_client(port: int = DEFAULT_PORT) -> int:
    print(f"Conectando con MiniFTP en {HOST}:{port}...")
    try:
        with socket.create_connection(
            (HOST, port), timeout=CLIENT_TIMEOUT_SECONDS
        ) as conn:
            conn.settimeout(CLIENT_TIMEOUT_SECONDS)
            files = request_file_list(conn)
            if not files:
                print("El servidor no tiene archivos disponibles.")
                return 0

            print("\nArchivos disponibles:")
            for number, entry in enumerate(files, start=1):
                print(
                    f"{number}. {entry['name']} "
                    f"({entry['size']} bytes)"
                )

            try:
                choice = input(
                    "\nSelecciona un número para descargar (q para salir): "
                ).strip()
            except EOFError:
                print("\nEntrada finalizada; no se inició ninguna descarga.")
                return 0

            if choice.casefold() in {"q", "salir"}:
                print("Descarga cancelada.")
                return 0
            if not choice.isdigit() or not 1 <= int(choice) <= len(files):
                raise ClientError("La selección no corresponde a un archivo.")

            entry = files[int(choice) - 1]
            name = validate_filename(entry["name"])
            download_dir = _ensure_download_dir(DOWNLOAD_DIR)
            destination = download_dir / name
            overwrite = False
            if destination_exists(destination):
                overwrite = _confirm_overwrite(name)
                if not overwrite:
                    print("Descarga cancelada; el archivo existente se conserva.")
                    return 0

            saved_path = download_file(
                conn, entry, download_dir=download_dir, overwrite=overwrite
            )
            print(f"Descarga completada: {saved_path}")
            return 0
    except (OSError, ProtocolError, ClientError, ConnectionClosed) as exc:
        print(f"No se pudo completar la operación: {exc}")
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Cliente local de MiniFTP.")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Puerto TCP local (predeterminado: {DEFAULT_PORT}).",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("El puerto debe estar entre 1 y 65535.")
    return run_client(args.port)


if __name__ == "__main__":
    raise SystemExit(main())
