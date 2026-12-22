# ESPHome para radiadores Cointra / Ferroli (ESP32-S2 + STM32)

Componente externo de ESPHome que sustituye al programa de fábrica del módulo WiFi
(ESP32-S2-MINI-1) y habla directamente con el STM32 que gobierna la resistencia,
la pantalla y el teclado. Así el radiador se controla en local, sin la nube.

**Estado: funciona en un radiador real montado y con 230 V (encender, consigna de
confort, cambio de modo, sonda y «calentando»). Sigue siendo experimental.**

## Qué hace

- Termostato (`climate`): encender y apagar, consigna de confort, temperatura de la
  sonda, si está calentando y el modo (confort, eco, antihielo).
- Sensores de código de error, potencia nominal y potencia estimada.
- Aviso de avería del enlace (`no_response`): se enciende si el STM32 lleva tres refrescos
  seguidos sin informar (con `refresh_interval: 60s`, unos 3 minutos). Mientras dura, la
  temperatura, «calentando», la ventana, el código de error y la potencia estimada salen
  como desconocidos. Conviene una automatización que avise: el modo del termostato no se
  puede dejar en blanco y se queda en lo último que se supo.
- `id(stm).set_var(numero, valor, bytes)` para cambiar cualquier otra variable desde
  una lambda, y `id(stm).request_vars()` para pedir todas.
- Con `log_frames: true` (apagado por defecto) vuelca en el log cada mensaje enviado y recibido.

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

Probado en dos radiadores de 1500 W. Con el radiador montado: los cuatro modos (1 antihielo, 2 eco, 3 confort, 4 programa),
confirmados en el informe del STM32; «calentando» (variable 1); y los cambios hechos en
el teclado, que llegan a ESPHome. Sin 230 V el STM32 da error 2 y una sonda de -1,5 °C.

Ajustes probados uno a uno y confirmados en el informe: brillo (0-100 %), duración del
brillo (1-240 s), bloqueo del teclado, detección de ventana abierta y límite de potencia
(%), todos de un byte; y la bajada en eco, en medios grados como la consigna. En el
informe, el bloqueo (26) y el límite (33) van seguidos de un byte de relleno (0x55). La
variable 32 es la potencia nominal en vatios. La temperatura antihielo es fija: el STM32
se queda en 7 °C pida lo que se le pida. La potencia estimada es nominal x límite mientras
calienta, no una medida.

Límite de potencia, medido con el contador de la casa: funciona por tiempo, en ciclos de
2 minutos. Al 50 % está 1 minuto a plena potencia y 1 minuto parado, así que baja la media
pero **no el pico**: no sirve para no pasarse de la potencia contratada. «Calentando»
sigue activo en las pausas y la potencia estimada es la media. El cambio se aplica al
empezar el ciclo siguiente. Un radiador de 1500 W nominales tomaba unos 1420 W.

Todavía sin comprobar:
- cómo se calcula la consigna en eco;
- los números exactos de las órdenes de cambio de modo, que salen del programa original;
- el aviso de ventana abierta con una ventana de verdad.

Cambios hechos en el teclado: encender, apagar y quitar el bloqueo (mantener ▲ y ▼ dos
segundos) se ven al momento, porque el STM32 manda la variable. Un cambio de modo llega,
según el programa original, como una orden (`SET_INSTRUCTION`): 3 ajustes, 4 manual,
5 antihielo, 6 eco, 7 confort, 8 programa y 10 horarios (1 y 2 son los informes). El
componente no interpreta lo que traen: pide los informes y se ve en un par de segundos.
No hay ningún mensaje de «tecla pulsada».

La orden 11 («EH») no viene del teclado: la manda el STM32 por su cuenta con el consumo de la
última hora. Según el programa original lleva la hora del dato (4 bytes), la energía (2, en
Wh) y la temperatura (2). Se ha visto llegar, pero el componente todavía no la usa.

Órdenes sin confirmar: cada orden se manda hasta tres veces, una cada medio segundo. El
componente enseña el valor pedido sin esperar y, si el STM32 no la confirma, vuelve a enseñar
lo último que este informó; así no sale «apagado» un radiador al que no le ha llegado la
orden. Una orden perdida no se repite después. Si lo que falta son los informes, salta
`no_response`: cuenta el informe y no cualquier mensaje, porque un STM32 que confirma pero no
informa tampoco sirve.

Probado en un radiador real cortando el enlace por dentro del ESP32, sin tocar la placa. Con
el corte en los dos sentidos, «encender» se vio 1,4 s y volvió a «apagado». Con el ESP sin
oír al STM32, el aviso saltó a los 190 s y se quitó a los 2 s de restaurarlo; en ese tiempo
el STM32 no aplicó una orden de brillo que sí podía oír. Al volver manda de golpe los
informes pendientes, pero los rellena al enviarlos: no son datos viejos. El resto de casos
(mudo desde el arranque, que confirma pero no informa, ruido y cortes cortos) se ha ensayado
con un STM32 simulado.

Hora: `SET_TIME` lleva la hora unix en UTC, el horario de verano en el byte 4 (suma una hora)
y el huso en el byte 5, en **cuartos de hora** (+1 h = 4). La pantalla enseña la suma. Mandar
las horas enteras deja el reloj 45 minutos atrasado en España.

Estado del WiFi: si se le dice al STM32 que no hay WiFi (estado 3), invierte los colores
de la pantalla y la deja así hasta que alguien toca un botón. Pasaba al arrancar la placa
y en cada microcorte, así que el componente nunca lo manda: no envía nada hasta la primera
conexión y después siempre «conectada». Un corte se ve en Home Assistant, no en la pantalla.

El brillo de la pantalla (variable 28) no se aplica al momento: el STM32 lo usa la
siguiente vez que se enciende el radiador. No sirve para encender la luz a voluntad, y no
se ha encontrado ninguna orden para la luz de fondo ni para el pitido.

El modo programa no se ofrece: sus horarios no se pueden editar desde aquí y sin ellos
el radiador se queda en 7 °C. Si se pone en el teclado, el termostato sale sin ningún
modo y al encenderlo desde Home Assistant pasa a confort.

Sin hacer: modo manual, programas semanales, contadores de energía y actualización
del STM32.

## Pulsador propio (opcional)

`estufa-ejemplo.yaml` trae comentado un pulsador entre **J1-4 (GPIO0) y J1-6 (GND)**:
pulsación corta para encender o apagar desde la propia placa (funciona sin Home Assistant)
y un evento «Pulsador» con `corta`, `doble`, `larga` y `soltar` para automatizaciones.
`soltar` llega al levantar el dedo tras una larga, para regular mientras se mantiene (por
ejemplo, una luz que sube con `brightness_move` de Zigbee2MQTT y se para al soltar;
comprobado). La doble, la larga y `soltar` no tocan el radiador. En Home Assistant, el
evento pasa a la última pulsación guardada al reconectarse la placa: en los disparadores,
usa `not_from: [unavailable, unknown]`.

**La masa de la placa no está aislada de la red**: medido, 110 Ω entre J1-6 y uno de los
polos del enchufe. El pulsador y sus cables quedan a la tensión de red. Solo vale un
pulsador de **250 V** empotrado en la carcasa, con los bornes y el cableado dentro, y
montado con el radiador desenchufado. Nunca un cable que salga fuera. GPIO0 es pin de
arranque: si está pulsado al dar la luz, la placa no arranca hasta soltarlo.

Hubo tres reinicios por software de la placa al apagar con el pulsador poco después de
encender, sin causa encontrada; luego no se repitió. El ejemplo incluye dos sensores: el
motivo del último reinicio y la hora de arranque. Hacen falta los dos, porque ESPHome no
borra el último motivo que guardó: tras una actualización por red, un reinicio por software
posterior seguiría saliendo como «Reboot request from esphome.ota».

## Antes de instalarlo

1. Guarda una copia completa de la flash original (4 MB) y comprueba su MD5. Sin ella
   no se puede volver al programa de fábrica.
2. Trabaja siempre con los 230 V desconectados: la placa no está aislada de la red.
3. Con ESPHome la app del fabricante deja de ver ese radiador.

## Uso

Copia `secrets.yaml.ejemplo` a `secrets.yaml`, pon tus datos y compila
`estufa-ejemplo.yaml` con ESPHome (probado con la 2026.12.1).
