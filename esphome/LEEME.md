# ESPHome para radiadores Cointra / Ferroli (ESP32-S2 + STM32)

Componente externo de ESPHome que sustituye al programa de fábrica del módulo WiFi
(ESP32-S2-MINI-1) y habla directamente con el STM32 que gobierna la resistencia,
la pantalla y el teclado. Así el radiador se controla en local, sin la nube.

**Estado: primera prueba en banco superada (sin 230 V): los dos chips se entienden,
encender y cambiar la consigna funcionan. Falta probarlo con el radiador montado.**

## Qué hace

- Termostato (`climate`): encender y apagar, consigna de confort, temperatura de la
  sonda, si está calentando y el modo (confort, eco, antihielo, programa).
- Sensores de código de error y de límite de potencia.
- `id(stm).set_var(numero, valor, bytes)` para cambiar cualquier otra variable desde
  una lambda, y `id(stm).request_vars()` para pedir todas.
- Con `log_frames: true` vuelca en el log cada mensaje enviado y recibido.

El termostato de verdad sigue siendo el STM32: si el ESP se cuelga o pierde el WiFi,
el radiador sigue regulando y se maneja desde su teclado.

## Protocolo

Puerto serie a 115200 8N1, ESP TX = GPIO12, ESP RX = GPIO13.
Trama: `0x55, LEN, TIPO, DATOS[LEN], CRC` (CRC-8 reflejado, polinomio 0x8C, inicio 0xA5,
sobre todo lo anterior). Cada trama se contesta con ACK (`TIPO 0xFF`) o NAK (`0xFE`).
Los tipos de mensaje y los números de variable están en `components/cointra_stm/cointra_stm.h`.

## Qué está comprobado y qué no

Comprobado con el radiador en marcha (programa original con el registro ampliado):
pines y velocidad, nombres y orden de los mensajes de arranque, posición de cada
variable en los dos informes, y que encendido es la variable 2 y la consigna la 5.

Comprobado ya con ESPHome hablando con el STM32: CRC, confirmaciones, presentación,
petición de variables (llegan los dos informes), la hora, encender y la consigna de
confort. Ojo: en «fijar variable» la consigna va en **medios grados** (50 = 25,0 °C),
aunque en los informes llega en décimas. El límite de potencia llega en vatios.

Todavía sin comprobar:
- los valores de modo 1, 2 y 4 (el 3, confort, sí está visto) y cambiar de modo;
- que la variable 1 es «calentando» y cómo se calcula la consigna en eco;
- la escala de las demás temperaturas al escribirlas (solo se escribe la de confort);
- el contenido exacto de «estado del WiFi» (el icono de la pantalla).

Sin hacer: modo manual, programas semanales, contadores de energía y actualización
del STM32.

## Antes de instalarlo

1. Guarda una copia completa de la flash original (4 MB) y comprueba su MD5. Sin ella
   no se puede volver al programa de fábrica.
2. Trabaja siempre con los 230 V desconectados: la placa no está aislada de la red.
3. Con ESPHome la app del fabricante deja de ver ese radiador.

## Uso

Copia `secrets.yaml.ejemplo` a `secrets.yaml`, pon tus datos y compila
`estufa-ejemplo.yaml` con ESPHome (probado con la 2026.12.1).
