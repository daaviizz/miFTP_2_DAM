# MiniFTP: arquitectura y plan de implementación

## Estado

El alumno ha aprobado implementar el diseño y sus decisiones pendientes se concretaron así: `127.0.0.1:5001` como destino predeterminado, mensajes de control limitados a 64 KiB, archivos limitados a 100 MiB, confirmación interactiva para reemplazar un archivo local, archivos regulares de primer nivel sin seguir enlaces simbólicos y selección mediante identificadores del último listado.

El diseño sigue las instrucciones comunes de [Copilot](../.github/copilot-instructions.md) y los [requisitos del proyecto](./requisitos.md).

## 1. Alcance y decisiones de diseño

MiniFTP será una aplicación educativa cliente-servidor, implementada exclusivamente con Python y su biblioteca estándar. El servidor escuchará únicamente en `localhost` y atenderá a un cliente cada vez. Ofrecerá los archivos de ejemplo de `servidor_archivos/`; el cliente guardará las descargas en `descargas/`.

Protocolo aprobado:

- Mensajes de control JSON codificados en UTF-8.
- Un prefijo binario de 4 bytes indica la longitud del mensaje JSON, en orden de red.
- El contenido del archivo se transmite como bytes sin transformación y se delimita mediante el tamaño exacto anunciado.
- El cliente solicita archivos mediante identificadores numéricos de la lista, nunca mediante rutas.

La transferencia se limita a 100 MiB por archivo. El tamaño máximo se aplica en el servidor antes de iniciar la transferencia y se valida también en el cliente.

## 2. Arquitectura y archivos

| Archivo | Responsabilidad |
|---|---|
| `servidor.py` | Crear el socket TCP local, aceptar conexiones secuencialmente y coordinar las solicitudes de una sesión. |
| `cliente.py` | Conectarse, pedir y mostrar el listado numerado, recibir la selección del usuario y guardar la descarga. |
| `protocolo.py` | Compartir el envío y recepción de mensajes de control, la lectura exacta de bytes y las reglas de validación del protocolo. |
| `tests/test_protocolo.py` | Comprobar el encuadre de mensajes y la lectura de datos parciales. |
| `tests/test_servidor.py` | Comprobar el listado, las descargas y los errores del servidor. |
| `tests/test_cliente.py` | Comprobar selección, destino local y comportamiento ante colisiones o interrupciones. |

El servidor será secuencial: terminará la sesión de un cliente antes de atender la siguiente conexión. No se utilizarán hilos.

## 3. Protocolo TCP propuesto

### Encuadre de mensajes de control

Cada mensaje de control tendrá la siguiente estructura:

```text
[4 bytes: longitud del JSON][JSON UTF-8]
```

Se rechazan mensajes de control mayores de 64 KiB. El límite evita aceptar accidentalmente mensajes de tamaño desproporcionado.

TCP es un flujo de bytes y no conserva los límites de los mensajes enviados. Una recepción puede obtener solo una parte del prefijo o del JSON, o bytes de una lectura pueden llegar en fragmentos distintos de los enviados. Por ello, el receptor debe leer hasta completar primero los cuatro bytes del prefijo y luego la cantidad de bytes indicada.

### Solicitar y mostrar el listado: LIST

Petición:

```json
{"op":"LIST"}
```

Respuesta satisfactoria:

```json
{
  "type":"LIST_OK",
  "files":[
    {"id":1,"name":"ejemplo.txt","size":108},
    {"id":2,"name":"archivo con espacios.txt","size":43},
    {"id":3,"name":"archivo_vacio.txt","size":0}
  ]
}
```

Los tamaños se expresan en bytes. El cliente muestra los archivos numerados; cada número corresponde al `id` devuelto por el servidor. Los espacios forman parte del nombre y no afectan al protocolo.

El servidor crea o actualiza los identificadores válidos al atender `LIST`. Un identificador solo será válido para el listado más reciente de esa sesión.

### Solicitar y transmitir una descarga: GET

Petición:

```json
{"op":"GET","id":2}
```

El cliente envía un identificador de la lista, no una ruta. Así, no puede solicitar directamente `..\archivo`, una ruta absoluta ni una ubicación fuera del directorio autorizado.

Inicio de transferencia:

```json
{"type":"GET_START","id":2,"name":"archivo con espacios.txt","size":43}
```

A continuación, el servidor transmite exactamente los bytes anunciados. Los enviará en bloques, por ejemplo de 4096 bytes; el tamaño del bloque no forma parte del protocolo y el cliente no debe depender de que cada recepción coincida con un bloque enviado.

Fin satisfactorio:

```json
{"type":"DONE","id":2}
```

El cliente lee exactamente `size` bytes y después espera el mensaje `DONE`. Si el tamaño es cero, no hay contenido que leer y se espera directamente `DONE`.

### Errores

Los errores detectados antes de iniciar una transferencia se responderán con un mensaje de control:

```json
{"type":"ERROR","code":"INVALID_ID","message":"El archivo seleccionado no está disponible."}
```

Códigos propuestos:

- `BAD_REQUEST`: JSON o estructura de petición inválidos.
- `UNKNOWN_OPERATION`: operación no reconocida.
- `INVALID_ID`: identificador ausente o no incluido en el listado vigente.
- `FILE_UNAVAILABLE`: archivo eliminado o no disponible desde el listado.
- `FILE_TOO_LARGE`: archivo mayor que el límite de transferencia acordado.
- `INTERNAL_ERROR`: error interno que impide completar la solicitud.

Si la conexión se interrumpe antes de recibir todos los bytes anunciados, el cliente marcará la descarga como incompleta y no la presentará como satisfactoria. Si el servidor falla después de enviar `GET_START`, cerrará la conexión: en mitad del contenido binario no debe enviar una respuesta JSON que el cliente pudiera confundir con bytes del archivo.

El servidor limpiará los recursos de la sesión desconectada y continuará aceptando conexiones. El cliente informará, al menos, de conexión rechazada, selección inválida, archivo no disponible, errores de escritura y descarga interrumpida.

## 4. Seguridad de las rutas y colisiones

- El servidor servirá únicamente archivos regulares directamente bajo `servidor_archivos/`; no recorrerá rutas proporcionadas por el cliente.
- No seguirá enlaces simbólicos que apunten fuera del directorio autorizado.
- Antes de abrir un archivo, comprobará que sigue disponible y dentro del directorio autorizado. Un archivo borrado o cambiado después del listado producirá un error.
- El identificador de `GET` se resolverá mediante el listado de la sesión. No se compondrá una ruta a partir de texto libre del cliente.
- El cliente tratará el nombre recibido como no confiable: solo aceptará un nombre de archivo, sin separadores de ruta ni componentes `.` o `..`, y comprobará que el destino pertenece a `descargas/`.
- Si ya existe un archivo con ese nombre, el comportamiento predeterminado será no sobrescribirlo. Solo se permitirá reemplazarlo después de una confirmación explícita del usuario. Si el usuario responde que no, la descarga se cancela.

## 5. Tamaño y transmisión de archivos

El tamaño anunciado es la cantidad de bytes que deben recibirse, no el número de bloques. El cliente contará los bytes recibidos y no considerará completa la transferencia hasta tener exactamente el tamaño esperado y recibir `DONE`. El servidor tampoco dará por completada la descarga si el archivo termina antes de lo anunciado.

El límite aprobado es de 100 MiB por archivo. El cliente y el servidor validan el tamaño antes de transferir o crear el archivo temporal de descarga.

## 6. Tareas y criterios de aceptación

### Tarea 1: implementar `protocolo.py`

Manejar prefijos y mensajes parciales, validar mensajes de control y leer cantidades exactas de bytes.

### Tarea 2: implementar `servidor.py`

Debe escuchar en loopback, atender una conexión a la vez, listar los archivos autorizados y responder a `GET`.

### Tarea 3: implementar `cliente.py`

Debe conectarse al puerto local configurado, mostrar el listado numerado, enviar la selección y guardar correctamente en `descargas/`.

### Tarea 4: completar pruebas e integración

Añadir pruebas a `tests/` y comprobar el flujo entre cliente y servidor en loopback.

### Criterios de aceptación

- El cliente obtiene y muestra el listado, permite elegir un archivo y descargarlo.
- El contenido descargado coincide byte por byte con el original, también para el archivo binario, el vacío y el nombre con espacios.
- Las pruebas confirman que un mensaje fragmentado se recibe correctamente y que una desconexión a mitad de una descarga no se informa como éxito.
- Las peticiones inválidas y los archivos no disponibles reciben errores comprensibles.
- Una petición manipulada no permite leer archivos fuera de `servidor_archivos/`.
- Una descarga existente no se sobrescribe sin confirmación explícita.
- El servidor no atiende conexiones concurrentemente ni conexiones remotas.

## 7. Pruebas previstas

- **Protocolo:** prefijo dividido entre varias recepciones; JSON parcial; mensajes de control demasiado grandes; lectura de contenido binario con bytes cero; archivo de tamaño cero.
- **Servidor:** LIST con varios tipos de archivo; GET con cada identificador válido; identificador inválido; petición malformada; archivo eliminado después del listado; intento de seleccionar una ruta en vez de un identificador; rechazo de enlaces simbólicos externos.
- **Cliente:** presentación numerada; descarga byte por byte; nombre con espacios; ruta de destino inválida; archivo de destino existente con respuesta de rechazo y confirmación; desconexión antes de completar la transferencia.
- **Integración:** ejecutar el cliente y el servidor en loopback y verificar que una descarga completa produce exactamente el contenido esperado.

Las pruebas utilizarán `unittest` y herramientas de la biblioteca estándar, sin añadir dependencias.

## 8. Decisiones aprobadas

1. **Puerto TCP:** `127.0.0.1:5001` por defecto; servidor y cliente aceptan el mismo puerto local mediante `--port`.
2. **Protocolo:** prefijo de 4 bytes en orden de red, seguido por JSON UTF-8; `DONE` confirma la transferencia completa.
3. **Tamaños máximos:** 64 KiB por mensaje de control y 100 MiB por archivo.
4. **Sobrescritura:** pedir confirmación explícita y cancelar si no se autoriza; no publicar archivos incompletos.
5. **Archivos autorizados:** archivos regulares de primer nivel en `servidor_archivos/`; no seguir enlaces simbólicos.
6. **Listado:** identificadores numéricos válidos únicamente para el listado más reciente de cada conexión.
