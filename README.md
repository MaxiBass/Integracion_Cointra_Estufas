# Integracion_Cointra_Estufas

Integración custom de Home Assistant para radiadores eléctricos WiFi
**Cointra** (marca de Ferroli), construida por ingeniería inversa de la app
oficial COINTRA ELECTRIC (no existe integración oficial ni de terceros).
Habla con la nube de Ferroli (`gateway.grupoferroli.es`): los radiadores no
exponen nada en la red local.

Historial de decisiones, pruebas y fallos resueltos: [`docs/DECISIONES.md`](docs/DECISIONES.md).

## Qué crea

- Un **dispositivo por radiador**, colgando del dispositivo de la cuenta, con:
  - un termostato (`climate`): encendido/apagado, temperatura objetivo y
    los modos de la app (confort, eco, antihielo, programa, manual). La
    temperatura actual solo se muestra con el radiador encendido: apagado,
    la nube da un valor congelado de la última vez que se usó, así que sale
    como desconocida. En modo programa la consigna la marca el horario de
    la app: HA no la muestra y no deja cambiarla (hay que pasar antes a otro
    modo),
  - interruptores «Bloqueo de teclado», «Detección de ventana abierta» y
    «Arranque adaptativo», y controles «Brillo de pantalla», «Duración del
    brillo» y «Límite de potencia» (en el apartado «Configuración» del
    dispositivo),
  - el sensor «Potencia estimada» (potencia nominal × límite mientras
    calienta; es una estimación, la nube no da consumo real),
  - los sensores «Calentando» y «Error» (este en «Diagnóstico»),
  - si se le ha dado una IP local: «Conexión local» (ping cada 5 minutos) y
    el botón «Comprobar disponibilidad ahora», los dos en «Diagnóstico».
    El botón solo sirve para recuperar el radiador antes: si no contesta,
    no cuenta como fallo.
- En el dispositivo de la cuenta: «Servidor Cointra», que indica si la nube
  responde.

Un radiador está «no disponible» si la nube no responde o si, teniendo IP,
falla el ping dos veces seguidas; vuelve en cuanto contesta a uno. «Error»
solo depende de la nube (con la nube caída no está disponible, aunque el
radiador conteste al ping), y «Conexión local» y «Servidor Cointra» siempre
están disponibles, porque son los que avisan.

Si la nube pide que se espere (HTTP 429) o falla (5xx), la siguiente
consulta se aplaza lo que pida (o 5 y 2 minutos) en vez de insistir.

La nube acepta las órdenes al momento, pero a veces tardan minutos en llegar
al radiador. Tras una orden, Home Assistant muestra lo pedido hasta que la
nube lo confirma (como mucho 5 minutos). Si no se confirma, vuelve a mostrar
lo que dice la nube y avisa con una notificación y, si se elige en
**Configurar**, también por una entidad de notificación (p. ej. Telegram).

Además, en la ficha de la integración (Ajustes → Dispositivos y servicios):

- **Configurar**: el intervalo de actualización con la nube (60 s por
  defecto, mínimo 15), la IP local de cada radiador y a quién avisar de las
  órdenes que no llegan.
- **Reconfigurar**: cambia la cuenta (correo y contraseña) sin borrar la
  integración ni perder sus entidades.
- Si Cointra deja de aceptar la contraseña, HA avisa y la pide de nuevo.
- **Descargar diagnóstico**: lo que devuelve la nube y el estado del ping,
  sin el correo, la contraseña, las IPs ni los nombres de los radiadores.
- Un radiador dado de baja en la app se puede eliminar desde su ficha.

## Instalación vía HACS

1. HACS → menú ⋮ → **Repositorios personalizados**.
2. URL: `https://github.com/MaxiBass/Integracion_Cointra_Estufas`,
   categoría **Integración**.
3. Instalar **Cointra Electric** desde HACS. Requiere **Home Assistant
   2026.11 o posterior**.
4. Reiniciar Home Assistant.
5. Ajustes → Dispositivos y servicios → Añadir integración → **Cointra Electric**,
   e introducir el correo y la contraseña de la cuenta de Cointra. Después
   pide, opcionalmente, la IP local de cada radiador.

## Instalación manual (sin HACS)

Copia `custom_components/cointra` a `/config/custom_components/cointra` en
tu HA y reinicia.

## Pruebas

```bash
python3 -m venv /tmp/hav-2026.12
/tmp/hav-2026.12/bin/pip install homeassistant==2026.12.0 icmplib==3.0.4 pillow
/tmp/hav-2026.12/bin/python tests/test_cointra.py
```

Conviene pasarlas también con la versión mínima (`homeassistant==2026.11.0`
en `/tmp/hav-2026.11`): algunos avisos de obsoleto solo salen en la más
nueva y algunos métodos solo existen desde la mínima.

Arrancan un Home Assistant real con una nube de Cointra simulada en
`127.0.0.1` y un ping simulado.

## Control local con ESPHome (experimental)

En [`esphome/`](esphome/LEEME.md) hay un componente de ESPHome que sustituye al
programa de fábrica del módulo WiFi del radiador (ESP32-S2) y habla directamente
con su STM32, sin pasar por la nube. Es independiente de esta integración, está
en pruebas y exige abrir el radiador: lee antes su LEEME.
