# MiniFTP

MiniFTP es un proyecto educativo para aprender una arquitectura cliente-servidor con Python y sockets TCP. El cliente consulta los archivos de ejemplo del servidor y descarga el seleccionado.

## Requisitos

- Python 3.9 o posterior.
- Solo se utilizan módulos de la biblioteca estándar; no hay dependencias externas.
- La comunicación se limita a `127.0.0.1` y el servidor atiende un cliente a la vez.
- El servidor solo ofrece archivos regulares de primer nivel en `servidor_archivos/`.
- El cliente guarda las descargas en `descargas/`.
- El protocolo es educativo y no implementa FTP real.

## Ejecución

Abre dos terminales en la carpeta raíz del proyecto.

En la primera, inicia el servidor:

```powershell
python servidor.py
```

El servidor escucha en `127.0.0.1:5001`. Para usar otro puerto local:

```powershell
python servidor.py --port 5002
```

En la segunda terminal, inicia el cliente:

```powershell
python cliente.py
```

Si configuraste otro puerto para el servidor, pásalo también al cliente:

```powershell
python cliente.py --port 5002
```

El cliente muestra el listado numerado. Selecciona un número para descargar o escribe `q` para salir. Si el nombre ya existe en `descargas/`, el cliente pide confirmación; por defecto no sobrescribe el archivo. Detén el servidor con `Ctrl+C`.

## Protocolo y límites

Los mensajes de control son objetos JSON UTF-8 precedidos por un entero de 4 bytes en orden de red. El contenido se envía por bloques de 4096 bytes y la respuesta anuncia su tamaño exacto. Los mensajes de control están limitados a 64 KiB y las descargas a 100 MiB. Una transferencia solo se publica en el destino tras recibir todos los bytes y la confirmación final del servidor.

## Pruebas

Desde la raíz del proyecto ejecuta:

```powershell
python -B -m unittest discover -s tests -v
```

La suite incluye pruebas del protocolo, del servidor, del cliente y una integración que utiliza loopback y archivos temporales.

## Documentación

- [Requisitos funcionales y técnicos](docs/requisitos.md)
- [Arquitectura y plan de implementación](docs/arquitectura.md)
- [Instrucciones comunes de Copilot](.github/copilot-instructions.md)

No se deben preparar commits ni publicar cambios salvo por el agente GitHub y con autorización explícita del alumno.
