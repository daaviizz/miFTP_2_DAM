"""Servidor local, secuencial, de MiniFTP."""

import argparse
import os
import socket
import stat
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from protocolo import (
    CHUNK_SIZE,
    MAX_FILE_SIZE,
    ConnectionClosed,
    ProtocolError,
    recv_control,
    send_control,
)


HOST = "127.0.0.1"
DEFAULT_PORT = 5001
BACKLOG = 1
CLIENT_TIMEOUT_SECONDS = 30
SERVER_FILES_DIR = Path(__file__).resolve().parent / "servidor_archivos"


class UnsafeFileError(OSError):
    """El archivo no es un archivo regular autorizado para transferir."""


def _is_reparse_point(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _resolve_root(root: Path) -> Path:
    metadata = root.lstat()
    if stat.S_ISLNK(metadata.st_mode) or _is_reparse_point(metadata):
        raise UnsafeFileError("El directorio de archivos no puede ser un enlace.")
    resolved_root = root.resolve(strict=True)
    if not resolved_root.is_dir():
        raise NotADirectoryError(str(resolved_root))
    return resolved_root


def list_files(root: Path = SERVER_FILES_DIR) -> List[Dict[str, object]]:
    """Devuelve archivos regulares de primer nivel, excluyendo enlaces."""
    resolved_root = _resolve_root(root)

    entries: List[Tuple[str, int]] = []
    for entry in resolved_root.iterdir():
        try:
            metadata = entry.lstat()
            if not stat.S_ISREG(metadata.st_mode) or _is_reparse_point(metadata):
                continue
            if entry.resolve(strict=True).parent != resolved_root:
                continue
        except (OSError, RuntimeError) as exc:
            print(f"Se omite el elemento no accesible {entry.name!r}: {exc}")
            continue
        entries.append((entry.name, metadata.st_size))

    entries.sort(key=lambda item: (item[0].casefold(), item[0]))
    return [
        {"id": index, "name": name, "size": size}
        for index, (name, size) in enumerate(entries, start=1)
    ]


def _open_authorized_file(root: Path, name: str):
    """Abre un archivo regular de primer nivel y rechaza enlaces simbólicos."""
    resolved_root = _resolve_root(root)
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "\x00" in name
    ):
        raise UnsafeFileError("El nombre no identifica un archivo autorizado.")

    candidate = resolved_root / name
    try:
        metadata = candidate.lstat()
        if not stat.S_ISREG(metadata.st_mode) or _is_reparse_point(metadata):
            raise UnsafeFileError("El elemento no es un archivo regular.")
        if candidate.resolve(strict=True).parent != resolved_root:
            raise UnsafeFileError("El archivo está fuera del directorio autorizado.")

        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(str(candidate), flags)
        file_obj = os.fdopen(descriptor, "rb")
        try:
            opened_metadata = os.fstat(file_obj.fileno())
            current_metadata = candidate.lstat()
            if (
                not stat.S_ISREG(opened_metadata.st_mode)
                or not stat.S_ISREG(current_metadata.st_mode)
                or _is_reparse_point(current_metadata)
                or candidate.resolve(strict=True).parent != resolved_root
                or not os.path.samefile(str(candidate), file_obj.fileno())
            ):
                raise UnsafeFileError(
                    "El archivo cambió o dejó de estar autorizado."
                )
        except (OSError, RuntimeError):
            file_obj.close()
            raise
        return file_obj
    except FileNotFoundError:
        raise


def _send_error(sock: socket.socket, code: str, message: str) -> None:
    send_control(sock, {"type": "ERROR", "code": code, "message": message})


def _handle_get(
    conn: socket.socket, root: Path, files_by_id: Dict[int, str], file_id: object
) -> None:
    if type(file_id) is not int or file_id not in files_by_id:
        _send_error(conn, "INVALID_ID", "El identificador no está en el listado vigente.")
        return

    name = files_by_id[file_id]
    try:
        file_obj = _open_authorized_file(root, name)
    except (OSError, RuntimeError):
        _send_error(conn, "FILE_UNAVAILABLE", "El archivo ya no está disponible.")
        return

    with file_obj:
        size = os.fstat(file_obj.fileno()).st_size
        if size > MAX_FILE_SIZE:
            _send_error(
                conn,
                "FILE_TOO_LARGE",
                "El archivo supera el límite de 100 MiB.",
            )
            return

        send_control(
            conn,
            {"type": "GET_START", "id": file_id, "name": name, "size": size},
        )

        remaining = size
        while remaining:
            chunk = file_obj.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                raise OSError("El archivo fuente terminó antes del tamaño anunciado.")
            conn.sendall(chunk)
            remaining -= len(chunk)

        send_control(conn, {"type": "DONE", "id": file_id})


def _process_request(
    conn: socket.socket,
    root: Path,
    files_by_id: Dict[int, str],
    request: Dict[str, object],
) -> bool:
    operation = request.get("op")
    if operation == "LIST":
        try:
            files = list_files(root)
        except (OSError, RuntimeError):
            _send_error(conn, "INTERNAL_ERROR", "No se pudo consultar el directorio.")
            return True

        files_by_id.clear()
        files_by_id.update(
            {int(entry["id"]): str(entry["name"]) for entry in files}
        )
        try:
            send_control(conn, {"type": "LIST_OK", "files": files})
        except ProtocolError:
            _send_error(
                conn,
                "LIST_TOO_LARGE",
                "El listado supera el tamaño máximo de un mensaje.",
            )
        return True

    if operation == "GET":
        _handle_get(conn, root, files_by_id, request.get("id"))
        return True

    _send_error(conn, "UNKNOWN_OPERATION", "La operación solicitada no existe.")
    return True


def handle_client(conn: socket.socket, root: Path = SERVER_FILES_DIR) -> None:
    """Procesa solicitudes secuenciales de una conexión hasta que se cierre."""
    files_by_id: Dict[int, str] = {}
    while True:
        try:
            request = recv_control(conn)
        except ConnectionClosed:
            return
        except ProtocolError as exc:
            try:
                _send_error(conn, "BAD_REQUEST", str(exc))
            except OSError as send_error:
                print(f"No se pudo responder a una petición inválida: {send_error}")
            return
        except OSError as exc:
            print(f"Error leyendo la solicitud del cliente: {exc}")
            return

        try:
            _process_request(conn, root, files_by_id, request)
        except (OSError, ProtocolError) as exc:
            print(f"Transferencia o respuesta interrumpida: {exc}")
            return


def serve_forever(port: int = DEFAULT_PORT, root: Path = SERVER_FILES_DIR) -> None:
    """Escucha solo en loopback y atiende un cliente a la vez."""
    resolved_root = _resolve_root(root)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, port))
        listener.listen(BACKLOG)
        actual_port = listener.getsockname()[1]
        print(
            f"MiniFTP escuchando en {HOST}:{actual_port}; "
            f"archivos: {resolved_root}. Ctrl+C para detener.",
            flush=True,
        )

        while True:
            conn, address = listener.accept()
            with conn:
                conn.settimeout(CLIENT_TIMEOUT_SECONDS)
                print(f"Cliente local conectado: {address[0]}:{address[1]}")
                handle_client(conn, resolved_root)
                print("Sesión finalizada.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Servidor local de MiniFTP.")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Puerto TCP local (predeterminado: {DEFAULT_PORT}).",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("El puerto debe estar entre 0 y 65535.")

    try:
        serve_forever(args.port)
    except KeyboardInterrupt:
        print("\nServidor detenido.")
        return 0
    except OSError as exc:
        print(f"No se pudo iniciar el servidor: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
