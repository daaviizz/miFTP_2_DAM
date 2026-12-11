# MiniFTP: contexto e instrucciones para Copilot

MiniFTP es un proyecto educativo para practicar comunicación cliente-servidor con Python y sockets TCP. El servidor ofrecerá archivos de ejemplo y un cliente podrá consultar el listado y descargar un archivo a su directorio local.

## Alcance y restricciones

- Utiliza exclusivamente Python y su biblioteca estándar; no añadas dependencias externas.
- La aplicación funcionará únicamente en `localhost` y atenderá a un cliente cada vez.
- No implementes el protocolo FTP real, hilos, acceso remoto ni acceso a archivos ajenos a los ejemplos del proyecto.
- Los archivos que sirve el servidor deben proceder de `servidor_archivos/`. Las descargas locales van en `descargas/`.
- Respeta `docs/requisitos.md` como referencia para los requisitos funcionales y técnicos.
- No implementes características que el usuario no haya pedido.

## Normas de trabajo

- Antes de editar, inspecciona los archivos relevantes y sigue las convenciones existentes.
- Mantén los cambios acotados, claros y fáciles de entender para un proyecto educativo.
- Añade o actualiza pruebas enfocadas cuando implementes o corrijas comportamiento.
- Ejecuta las comprobaciones disponibles y comunica sus resultados y cualquier limitación.
- No inventes requisitos ni afirmes verificaciones que no hayas realizado.
- Actualiza la documentación directamente relacionada cuando corresponda.
- No prepares commits ni publiques cambios por cuenta propia. Solo el agente de GitHub puede hacerlo y únicamente con autorización explícita.
- Al finalizar, resume brevemente los archivos modificados y las comprobaciones ejecutadas.
