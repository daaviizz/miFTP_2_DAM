"""Mensajes y lectura de bytes para el protocolo de MiniFTP."""

import json
import struct
from typing import Any, Dict


CONTROL_HEADER_SIZE = 4
MAX_CONTROL_SIZE = 64 * 1024
MAX_FILE_SIZE = 100 * 1024 * 1024
CHUNK_SIZE = 4096


class ProtocolError(Exception):
    """El otro extremo ha enviado datos que no respetan el protocolo."""


class ConnectionClosed(EOFError):
    """La conexión terminó antes de recibir todos los bytes esperados."""


def encode_control(message: Dict[str, Any]) -> bytes:
    """Codifica un mensaje JSON con un prefijo de longitud de cuatro bytes."""
    try:
        payload = json.dumps(message, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ProtocolError("No se pudo codificar el mensaje de control.") from exc

    if not payload or len(payload) > MAX_CONTROL_SIZE:
        raise ProtocolError("El mensaje de control está vacío o supera el límite.")

    return struct.pack("!I", len(payload)) + payload


def send_control(sock: Any, message: Dict[str, Any]) -> None:
    """Envía un mensaje de control completo."""
    sock.sendall(encode_control(message))


def recv_exact(sock: Any, size: int) -> bytes:
    """Recibe exactamente size bytes o informa de una desconexión prematura."""
    if size < 0:
        raise ValueError("El tamaño solicitado no puede ser negativo.")

    chunks = bytearray()
    while len(chunks) < size:
        remaining = size - len(chunks)
        chunk = sock.recv(min(CHUNK_SIZE, remaining))
        if not chunk:
            raise ConnectionClosed(
                "La conexión terminó tras recibir "
                f"{len(chunks)} de {size} bytes."
            )
        chunks.extend(chunk)
    return bytes(chunks)


def recv_control(sock: Any) -> Dict[str, Any]:
    """Recibe y valida un mensaje de control enmarcado."""
    header = recv_exact(sock, CONTROL_HEADER_SIZE)
    (payload_size,) = struct.unpack("!I", header)
    if payload_size == 0 or payload_size > MAX_CONTROL_SIZE:
        raise ProtocolError("Longitud de mensaje de control no válida.")

    payload = recv_exact(sock, payload_size)
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("El mensaje de control no contiene JSON válido.") from exc

    if not isinstance(message, dict):
        raise ProtocolError("El mensaje de control debe ser un objeto JSON.")
    return message
