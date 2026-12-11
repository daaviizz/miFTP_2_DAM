# Requisitos de MiniFTP

## Objetivo

Desarrollar una aplicación educativa cliente-servidor que permita consultar y descargar archivos de ejemplo mediante sockets TCP de Python. El proyecto no implementa el protocolo FTP real.

## Requisitos funcionales

1. El servidor ofrece los archivos de ejemplo ubicados en `servidor_archivos/`.
2. Un cliente puede conectarse al servidor y consultar los nombres de los archivos disponibles.
3. El cliente puede seleccionar un archivo de la lista y descargarlo en `descargas/`.
4. La descarga debe conservar el contenido del archivo, incluidos archivos binarios y archivos vacíos.
5. El cliente y el servidor deben comunicar los errores de conexión, selección o transferencia de forma comprensible.

## Requisitos técnicos y límites

- Implementar exclusivamente con Python y módulos de su biblioteca estándar.
- Usar sockets TCP y limitar la comunicación a `localhost`.
- Atender a un único cliente a la vez; no utilizar hilos.
- Limitar la escucha del servidor a `127.0.0.1` y el puerto predeterminado 5001.
- Enmarcar los mensajes de control con un prefijo de longitud de 4 bytes y JSON UTF-8; limitar cada mensaje de control a 64 KiB.
- Transmitir archivos por bloques, indicando su tamaño exacto; limitar cada descarga a 100 MiB y detectar desconexiones antes de completar la transferencia.
- No implementar FTP real ni permitir acceso remoto.
- El servidor solo debe ofrecer archivos regulares de primer nivel del directorio `servidor_archivos/`; no debe servir rutas arbitrarias ni seguir enlaces simbólicos.
- Guardar las descargas del cliente en `descargas/`.
- No sobrescribir una descarga local existente sin autorización explícita; descartar las descargas incompletas.
- Mantener pruebas del proyecto en `tests/`.
- No incluir credenciales, secretos, entornos virtuales ni cachés en el control de versiones.

## Casos de ejemplo

`servidor_archivos/` incluye archivos de texto, binario, vacío y un archivo cuyo nombre contiene espacios para facilitar las pruebas.

## Fuera de alcance

- Compatibilidad con clientes o servidores FTP.
- Conexiones desde otros equipos o redes.
- Transferencias concurrentes o uso de hilos.
- Acceso a archivos distintos de los ejemplos incluidos en el proyecto.
