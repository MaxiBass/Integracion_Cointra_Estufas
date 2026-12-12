# Cointra Electric — Registro de decisiones y problemas resueltos

Integración custom de Home Assistant para radiadores eléctricos WiFi
Cointra (marca de Ferroli), construida por ingeniería inversa de la app
oficial COINTRA ELECTRIC (Android, paquete `com.csa.cointra.hc`), ya que
no existe integración oficial ni de terceros.

Este documento NO explica qué hace el código (ver manifest.json / los
docstrings de cada fichero). Es un historial de por qué se hizo así, qué
se probó y falló antes, y qué queda pendiente.

---

## 1. Cómo se descubrió la API (ingeniería inversa)

### 1.1. Primer intento: identificar el proveedor cloud

Hipótesis inicial: la app tenía toda la pinta de un dispositivo IoT
"white-label" (vinculación por QR, sin hub físico), así que se sospechó
que usaba Tuya por debajo (patrón muy común en este tipo de hardware).

**Se descartó tras comprobar:**
- El APK no contiene ninguna referencia a `tuya`, `thingclips` ni
  `thing.smart` (se hizo `grep` sobre `classes.dex` y sobre los bundles
  JS).
- No aparece "Powered by Tuya" en la app.

**Conclusión real:** es una nube propietaria de Ferroli
(`gateway.grupoferroli.es`), no hay forma de operar el radiador 100% en
local. El firmware WiFi es un módulo Espressif (ESP32/ESP8266) — se
confirmó por la presencia de los ficheros de protocolo de aprovisionamiento
`cloud_pb.js`, `sec0_pb.js`, `sec1_pb.js`, `session_pb.js`,
`wifi_config_pb.js`, `wifi_scan_pb.js` (son del SDK de
`esp-idf-provisioning`), pero ese protocolo solo se usa en el emparejamiento
inicial por BLE/SoftAP — una vez emparejado, el radiador habla directo con
la nube de Ferroli por HTTPS, no expone nada en la LAN.

### 1.2. Estructura de la app: cambió de framework entre versiones

El primer APK descargado (de un sitio de terceros tipo apkpure) era la
versión **1.1.3.1** (de 2020), una app **Ionic 2 + Cordova** con webpack de
chunks numéricos (`assets/www/build/*.js`). Ese APK apuntaba a
`https://gateway.grupoferroli.es/APIGWR` — pero esa ruta ya no existe (da
404 de IIS, y la raíz del dominio devuelve la página de bienvenida por
defecto de IIS, señal de que ahí no hay nada desplegado hoy).

Hubo que sacar el **APK real instalado en el móvil** vía `adb pull` (no
fiarse de sitios de descarga de terceros, que sirven versiones
desactualizadas). La versión real en uso era la **2.1.7**, migrada a
**Angular + Capacitor** (bundles con hash tipo
`main.875d7bfbddc5ec0ba4f3.js` en `assets/public/`, ya no Cordova puro).

**Lección aprendida:** el path base cambió de `/APIGWR` a `/APIGW` (sin la
R) entre esas dos versiones. Si en el futuro la integración deja de
funcionar de golpe, lo primero a comprobar es si Ferroli ha vuelto a mover
la ruta base — hay que repetir el proceso de `adb pull` + grep sobre los
bundles JS para localizar el nuevo `apiURL`.

### 1.3. Limitación de `grep` en macOS

Al buscar contexto amplio alrededor de coincidencias en los bundles JS
(que vienen minificados en una sola línea gigante), `grep -E` con
`.{n}` por encima de 255 repeticiones falla en macOS/BSD
(`grep: maximum repetition exceeds 255`). Se resolvió cambiando a scripts
Python (`re.finditer` + slicing manual del string) en vez de depender de
`grep` para contexto largo.

---

## 2. Mapa de la API (verificado empíricamente, no solo leído del código)

Base URL actual (app 2.1.7): `https://gateway.grupoferroli.es/APIGW`
Backend real (visible en un stack trace de error 500 filtrado durante las
pruebas): ASP.NET / Entity Framework —
`ATC.Comunicaciones.WebAPI.Controllers.RadiadorController`, IIS.

- **Login**: `POST /token`, body `application/x-www-form-urlencoded`:
  `grant_type=password&username=...&password=...&client_id=AppCointra`.
  `client_id` es un valor fijo hardcodeado en la app (`AppCointra`), no un
  secreto de usuario.
- **Refresh**: mismo endpoint, `grant_type=refresh_token&refresh_token=...&client_id=AppCointra`.
  Expira en ~1199s (~20 min).
- **Listar instalaciones**: `GET /api/Instalaciones` (sin parámetros).
  Ojo: en versiones antiguas de la app este modelo no existía (era
  Usuario→Gateway directo); en la 2.1.7 la jerarquía real es
  Usuario→**Instalación**→Gateway→Zona→Radiador.
- **Gateways de una instalación**: `GET /api/Gateway?IdInstalacion=X`.
- **Radiadores**: `GET /api/Radiador?IdInstalacion=X&IdZona=0` (en esta
  instalación concreta, cada radiador es su propio "gateway" individual —
  `IdRadiador` == `IdGateway`, sin zonas intermedias reales, de ahí
  `IdZona=0` fijo).
- **Cambiar un radiador**: `PUT /api/Radiador` — ver sección 3, tiene
  comportamiento no obvio importante.
- **Consumo** (confirmado, con datos reales): `GET /api/Radiador/{IdRadiador}/consumo/{periodo}`
  donde `{periodo}` es una palabra clave literal: `diario` | `semanal` |
  `mensual` | `anual` (NO una fecha, como se probó erróneamente al
  principio — se perdió tiempo probando formatos de fecha antes de
  encontrar en el JS que el parámetro es un string fijo). Devuelve
  `ConsumoValle`/`ConsumoPico` (probablemente kWh, sin confirmar unidad
  exacta), `PrecioValle`/`PrecioPico`, y un array `detalleConsumo` con
  desglose horario/diario/mensual según el periodo. **Decisión: no se usó
  en la integración** (ver sección 4.7) por ser un agregado retrospectivo,
  no una medición en tiempo real, y ser el endpoint menos usado de la app
  (mayor riesgo de que quede desactualizado).

### 2.1. Autenticación — por qué OAuth2 password grant vía formulario, no config_flow "estándar" simple

Se implementó un `config_flow` completo con reautenticación (ver sección
4.1/4.2) porque el token expira cada ~20 min y requiere refresh_token — no
es una API key estática. Sin un mecanismo de refresh automático + reauth
ante fallo, la integración se quedaría muerta cada 20 minutos.

---

## 3. Bugs raros y comportamientos inesperados de la API (el contenido más importante de este documento)

### 3.1. El `PUT /api/Radiador` aplica el cambio a TODOS los radiadores si `idInstalacion` no es 0

Este fue el hallazgo más importante y menos obvio de toda la sesión.

**Síntoma:** al mandar `PUT /api/Radiador` con
`{"Zones": [], "Heaters": ["<id_radiador>"], "Cambios": [...], "idCia": <idCia>, "idInstalacion": <id real>}`
(usando el `idInstalacion` real de la cuenta), el servidor devolvía
`"traza":"COUNT: 2"` y el campo `Heaters` en la respuesta traía **ambos**
radiadores de la instalación, no solo el que se pidió. Se comprobó con un
`GET` posterior: el cambio se había aplicado a los dos radiadores, no solo
al indicado en `Heaters`.

**Diagnóstico:** se probó primero `Zones: []` sin más campos → error 500
de Entity Framework (`NotSupportedException`, "No se puede crear un valor
constante NULL de tipo List<int>"), porque faltaban `idCia`/`idInstalacion`
en el body y el backend intentaba hacer un `.Contains()` sobre una lista
null. Al añadir esos dos campos con el `idInstalacion` real, el error 500
desapareció, pero apareció el bug de "aplica a todos". Se probó también
`Zones: [0]` (la zona real de ambos radiadores) → mismo resultado, sigue
aplicando a ambos, porque los dos radiadores comparten la misma
`IdZona: 0`.

**La causa real** (encontrada comparando con cómo la propia app arma el
payload en `heater-slides.page.ts`, función `enviarCambiosDatos()`): el
filtro de "a qué radiadores aplicar" lo hace el backend usando
`Zones`/`idInstalacion`, e **ignora completamente `Heaters` como filtro**
cuando `idInstalacion` apunta a una instalación real — `Heaters` solo se
usa para poblar `HeatersForFirebase` (notificaciones push), no para
decidir el alcance de la escritura.

**La solución que funciona** (verificada con `"traza":"COUNT: 1"` y
confirmando con GET que solo cambió el radiador esperado):
```json
{
  "Zones": [],
  "Heaters": ["<id_radiador>"],
  "Cambios": [...],
  "idCia": <idCia>,
  "idInstalacion": 0
}
```
Con **`idInstalacion: 0`** (no el real), el backend cae en el camino de
código que sí respeta `Heaters` como filtro. Esto está codificado tal
cual en `api.py::set_radiador()` con un comentario explicando el motivo —
**no tocar ese `0` sin volver a verificar contra la API real**, no es un
valor arbitrario ni un placeholder, es el valor que hace que el filtro
correcto se active.

### 3.2. Los campos de "configuración" y "estado en tiempo real" para `VentanasAbiertas` y `ArranqueAdaptativo` son campos DISTINTOS, no covarían

**Síntoma:** el switch de "Detección de ventana abierta" (`switch.py`)
parecía no responder al pulsarlo — el `PUT` se aplicaba correctamente
(confirmado con logs y traza del servidor) pero el estado mostrado en HA
no cambiaba.

**Causa:** el JSON de un radiador trae `VentanasAbiertas` (bool: ¿está la
función activada?) y `VentanasAbiertasStatus` (bool: ¿se está detectando
una ventana abierta ahora mismo?) como campos **independientes**. Lo mismo
con `ArranqueAdaptativo`/`ArranqueAdaptativoStatus`. La primera versión del
switch leía `is_on` priorizando el campo `*Status`, asumiendo que era la
fuente de verdad más "fresca" — hipótesis incorrecta.

**Verificación empírica** (se hizo explícitamente para no asumir, con
`PUT` + `GET` inmediato antes/después):
- Escribir `VentanasAbiertas: false` → el campo `VentanasAbiertas` cambió
  a `false`; `VentanasAbiertasStatus` se quedó en `false` sin moverse (ya
  estaba así antes también).
- Escribir `ArranqueAdaptativo: true` → `ArranqueAdaptativo` cambió a
  `true`; `ArranqueAdaptativoStatus` se quedó en `false`, sin moverse.

**Conclusión:** el campo `*Status` es la detección/aplicación en tiempo
real por el propio hardware (si hay una ventana abierta detectada ahora
mismo, o si el arranque adaptativo está actuando ahora mismo), no un
reflejo de la configuración. **El switch debe leer y escribir siempre el
campo base**, nunca el `*Status`. El `*Status` se dejó como atributo
informativo extra (`detectado_ahora_mismo`) en vez de descartarlo.

Con `TecladoBloqueado` no se manifestó nunca este bug porque ese campo no
tiene una variante `*Status` separada — lee y escribe el mismo nombre de
campo.

### 3.3. El brillo/duración de brillo no se aplicaba desde HA aunque sí desde la app oficial

**Síntoma:** cambiar el slider de brillo o duración desde Home Assistant
no producía ningún cambio visible en el radiador ni en la app oficial,
pero el mismo cambio hecho desde la app sí funcionaba y se reflejaba
correctamente en HA (lectura).

**Causa:** Home Assistant, al mandar el valor del `number.async_set_native_value(value: float)`,
pasaba `value` tal cual a `str()`, lo que produce `"10.0"` en vez de
`"10"`. La API de Cointra, igual que ya se había visto con el bug de
`Zones`/`Heaters`, es sensible a que el payload coincida exactamente con
el formato que manda la app oficial (que siempre manda enteros sin parte
decimal para estos campos) — con `"10.0"` el servidor responde 200 OK
pero descarta el cambio silenciosamente, sin ningún error visible.

**Fix:** en `number.py`, antes de mandar el valor, se comprueba si es un
entero exacto (`float(value).is_integer()`) y si es así se manda como
`str(int(value))` en vez de `str(value)`. Esto es genérico para
`Brillo`, `DuracionBrillo` y `LimitePotencia`.

**Patrón general a tener en cuenta para el futuro:** la API de Cointra
puede aceptar un `PUT` con 200 OK y aun así **no aplicar el cambio** si el
formato del valor no coincide byte a byte con lo que espera (visto dos
veces: aquí con el formato numérico, y en 3.1 con el alcance
`Zones`/`Heaters`). Un 200 OK no es garantía de que el cambio se haya
aplicado — conviene verificar siempre con un `GET` posterior al depurar
comportamientos nuevos de esta API.

### 3.4. `Err_Offline`, `LastOnline` y `MarcaTiempo` no reflejan desconexión física real

Se intentó usar estos tres campos para detectar si un radiador está
físicamente desconectado de la corriente. **Verificado como no fiable**:
en pruebas con radiadores realmente desenchufados durante horas,
`Err_Offline` se mantuvo siempre en `false`, `LastOnline` siempre en
`0001-01-01T00:00:00` (valor por defecto/nunca seteado), y `MarcaTiempo`
siempre en `0`. La nube de Cointra simplemente no implementa esta
detección server-side, o no la expone en este endpoint.

**Se investigó también `CurrentUTCDate`** como posible heartbeat
(hipótesis: "última vez que el radiador reportó datos a la nube"). Se
hizo una prueba temporal real: dos consultas al mismo radiador separadas
por >1 minuto, con el radiador encendido y conectado. Resultado:
`CurrentUTCDate` se quedó exactamente igual en ambas consultas (congelado).
**Conclusión: `CurrentUTCDate` tampoco es un heartbeat en tiempo real** —
es probablemente el timestamp de algún evento puntual (último cambio
hecho desde la app, o similar), no algo que avance mientras el radiador
está simplemente conectado. Descartado como señal de disponibilidad.

Se hizo también una búsqueda de términos alternativos en el código de la
app (`rssi`, `signal`, `isOnline`, `heartbeat`, `lastSeen`, etc.). El único
`rssi` real encontrado pertenece al escaneo de redes WiFi durante el
emparejamiento inicial del dispositivo (protocolo Espressif), no a un dato
reportado de forma continua una vez configurado.

**Conclusión final, tras agotar razonablemente las vías del lado cloud:**
la API de Cointra no expone ninguna señal fiable de conectividad real del
dispositivo. La solución adoptada fue **ping ICMP local** (ver sección
4.4), no un workaround adicional sobre la nube.

### 3.5. `ping` por subprocess no es fiable dentro del contenedor de Home Assistant

Al implementar la comprobación de disponibilidad por ping, la primera
versión llamaba al binario `ping` del sistema vía
`asyncio.create_subprocess_exec`. Se corrigió **antes de que fallara en
producción**, al caer en la cuenta de que muchas instalaciones de Home
Assistant OS no tienen el binario `ping` disponible o no tienen permisos
de socket raw dentro del contenedor — motivo por el cual la integración
oficial "Ping" de HA usa la librería `icmplib` (ICMP puro en Python) en
vez de invocar al binario del sistema. Se replicó el mismo patrón que usa
esa integración oficial: intento en modo `privileged=True` (socket raw,
requiere `CAP_NET_RAW`) con fallback automático a `privileged=False` si
falla por permisos. `icmplib` se añadió como dependencia en
`manifest.json` (`requirements`), instalada automáticamente por HA.

**Corrección (v0.7.0):** ese fallback nunca llegó a funcionar. Sin permiso
para sockets raw, icmplib lanza `SocketPermissionError`, que **no** es un
`OSError` (hereda de `ICMPLibError` → `Exception`); el código solo
capturaba `OSError`, así que caía en el `except Exception` genérico y daba
el radiador por caído. En el HA de casa no se notaba porque el contenedor
corre como root y el modo privilegiado funciona. Ver §6.1.

### 3.6. Al combinar ping local + nube, se perdió sin querer la señal de "servidor caído"

Al añadir la disponibilidad basada en ping local (`ping_status`), las
propiedades `available` de `climate`/`switch`/`number` se sobreescribieron
por completo, dejando de usar el `coordinator.last_update_success` que
`CoordinatorEntity` gestiona automáticamente por defecto. Esto significa
que si la nube de Cointra se cae del todo (login falla, timeout, etc.), el
`DataUpdateCoordinator` conserva los últimos datos buenos en
`coordinator.data` (solo marca `last_update_success = False`, no vacía los
datos) — así que las entidades habrían seguido mostrando **datos
cacheados obsoletos como si fueran actuales**, sin ningún indicio de que
la fuente real (la nube) no responde.

**Fix:** todas las propiedades `available` ahora comprueban
`self.coordinator.last_update_success` explícitamente, ANDed con el
resultado del ping local. Ambas señales son independientes y se
comprueban por separado (una puede fallar sin que falle la otra: la nube
puede caerse sin que el radiador esté desconectado, y viceversa).

### 3.7. Comillas inteligentes de macOS rompiendo comandos `curl` pegados en Terminal

Detalle menor pero costó un par de vueltas: al escribir/pegar comandos
`curl` directamente en Terminal.app de macOS con "Smart Quotes" activado,
las comillas rectas (`"`) se autoconvertían en comillas tipográficas
(`"` `"`), rompiendo el parseo del comando sin ningún mensaje de error
obvio (el error resultante fue un 404 que parecía un problema de la API,
no de sintaxis del shell). Se resolvió usando heredocs (`cat > file.sh <<
'EOF' ... EOF`) para escribir los scripts, que no sufren la
autocorrección.

### 3.8. Con el radiador apagado, `TempActual` se queda congelada (v0.7.1, 14/10/2026)

Apagado, el radiador no le manda la temperatura a la nube, y la nube sigue
devolviendo la última que recibió. Visto en el recorder de casa, del 14/09
al 14/10/2026, con los dos radiadores:

- Uno marcó **26,8 °C durante 24 días seguidos** (del 14/09 al 08/10) y el
  otro 24,2 °C, todo ese tiempo apagados. Ni un solo cambio de temperatura
  estando apagados, en un mes en el que la casa pasó de calor a fresco.
- La temperatura solo cambia al **encender** el radiador, y no en el primer
  sondeo: el que sigue al encendido aún trae el valor viejo, y el real llega
  en el siguiente (10–40 s después). Por ejemplo, 26,8 → 22,3 °C al encender
  el 08/10, y desde entonces otra vez fijo en 22,3 °C con el radiador apagado.
- Que los dos marcaran a la vez exactamente 22,3 °C el 14/10 era casualidad,
  no un radiador leyendo los datos del otro.

Hasta la v0.7.0, `current_temperature` mostraba ese valor congelado como si
fuera la temperatura de la habitación. Ninguna automatización de casa lo
usaba, pero los paneles sí lo enseñaban.

**Decisión de Maxi**: con el radiador apagado, `current_temperature` es
`None` («desconocida»); encendido, el `TempActual` de la nube como siempre.
La consigna (`temperature`) se sigue mostrando apagado: esa sí es real.

**Lo que no cubre:** la primera lectura tras encender todavía puede ser la
vieja, durante un sondeo (como mucho el intervalo de refresco, 60 s por
defecto). Taparla obligaría a adivinar cuándo llega el valor nuevo, la misma
clase de inferencia que se descartó en §4.6; un minuto de dato viejo justo al
encender no lo merece. Tampoco se sabe si, con el radiador encendido mucho
rato, la nube actualiza la temperatura de forma continua o solo a ratos: en
el mes revisado nunca estuvo encendido más de unos minutos.

Prueba: «temperatura con el radiador apagado» en `tests/test_cointra.py`
(contra la v0.7.0 falla: apagado muestra los 26,8 °C congelados).

---


### 3.9. Con el radiador apagado, `Calentando` también se queda congelado (v0.7.2, 25/10/2026)

Lo mismo que `TempActual` (§3.8): al apagar, la nube deja `Calentando` como
estaba. En casa, el 24/10 Matrimonio se apagó a las 00:19 con la resistencia
activa y la nube siguió dando `Encendido: false` + `Calentando: true` toda la
noche: «Potencia estimada» marcó 1500 W y «Calentando» siguió encendido con
el radiador apagado.

Ahora solo se considera que calienta si además está encendido
(`CointraRadiadorEntity._calentando`), y lo usan la potencia estimada, el
sensor «Calentando» y la acción del termostato.

### 3.10. Temperaturas con nombres `native_*`: exige HA 2026.11 (v0.7.3, 05/11/2026)

HA 2026.11 marca como obsoletos `temperature_unit`, `current_temperature` y
`target_temperature` de `ClimateEntity` (dejan de funcionar en 2027.11) y
escribe un aviso al cargar `climate.py`. Se pasó a `_attr_native_temperature_unit`,
`native_current_temperature` y `native_target_temperature`. Los atributos del
estado se siguen llamando igual, así que paneles y automatizaciones no cambian.

Esos nombres no existen en HA 2026.10 ni anteriores, por eso `hacs.json` pide
2026.11.0 como mínimo y las pruebas pasaron a esa versión.

`_attr_min_temp`, `_attr_max_temp` y `_attr_target_temperature_step` **no**
cambian: en HA 2026.11.0 siguen con esos nombres (comprobado en
`homeassistant/components/climate/entity.py`; no existen `native_min_temp`
ni similares) y no dan aviso. No hay que tocarlos.

### 3.11. DeviceInfo es una dataclass: no desempaquetarla (v0.7.5, 03/12/2026)

Tras actualizar a HA 2026.12.0, el registro avisaba en cada arranque:

> Detected that custom integration 'cointra' calls `DeviceInfo.keys()` or
> unpacks it; use `as_dict()` instead, which is deprecated as device infos
> are dataclasses at custom_components/cointra/__init__.py, line 55 … This
> will stop working in Home Assistant 2027.12.0

`DeviceInfo` es una dataclass desde HA 2026.11 (antes, un `TypedDict`). En
2026.11 todavía aceptaba las operaciones de diccionario sin avisar; en
2026.12 avisan y en 2027.12 dejan de funcionar: `**info`, `keys()`,
`items()`, `info[...]`, `get()`, `"x" in info`, `update()` y comparar con un
dict. Es lo mismo que pasó en Omada IP Groups (su DECISIONES §12, v0.4.1).

**El único sitio afectado** era el alta del dispositivo de la cuenta en
`async_setup_entry`: `async_get_or_create(config_entry_id=…,
**cuenta_device_info(entry))`. Se revisó todo lo demás: los `DeviceInfo` se
crean con argumentos por nombre y se devuelven en `device_info`, que HA
consume como dataclass sin avisar; los otros `**`, `.get()`, `.items()` y
`dict(...)` del código y de las pruebas son sobre diccionarios normales (datos
de la nube, `entry.data`/`options`, `kwargs`, el formulario).

**Arreglo:** `async_get_or_create_from_info(config_entry_id=…,
device_info=cuenta_device_info(entry))`, el método de HA para registrar un
dispositivo desde un `DeviceInfo`. Existe desde 2026.11 (no en 2026.9), que
ya era el mínimo de `hacs.json` desde la v0.7.3, así que no cambia.

Cuidado para el futuro: `as_dict()` incluye los campos puestos a `None`, que
**borran** ese dato en el registro; un campo que no se quiera tocar no se
pasa. `dataclasses.asdict()` tampoco sirve: devuelve todos los campos, con el
centinela `Undefined` en los que no se pusieron.

**Pruebas:** con la v0.7.4 y HA 2026.12.0 fallaban 3 comprobaciones, todas con
el aviso de casa; con 2026.11.0 pasaban, porque esa versión aún no avisa.
Nuevas: «no trata DeviceInfo como un diccionario» tras el alta; que el
dispositivo de la cuenta conserva nombre, fabricante, modelo y tipo servicio;
que al reconfigurar toma el correo nuevo sin duplicarse; y un barrido final de
avisos de obsoleto de todo el recorrido (HA avisa solo la primera vez de cada
línea). Con la v0.7.5, 139 comprobaciones OK en 2026.12.0 y en 2026.11.0.

**Actualización simulada** de la 0.7.4 a la 0.7.5 sobre el mismo `.storage`,
en dos procesos (como un reinicio), con las dos versiones de HA: la misma
entrada, los mismos 3 dispositivos (con el mismo id, nombre, fabricante,
modelo, tipo y padre) y las mismas 25 entidades; con 2026.12, el aviso sale con
la 0.7.4 y desaparece con la 0.7.5.

### 3.12. Corte local por relé cuando la nube no apaga (v0.8.0, 09/12/2026)

**Qué pasó en casa el 09/12/2026.** La nube de Ferroli falló de 07:08 a 10:08
(HTTP 500 y tiempos agotados; «Servidor Cointra» cayó seis veces) y el radiador
de un dormitorio dejó de comunicarse con ella hacia las 06:52: de 08:09 a 09:13 la nube
devolvía siempre 24,9 °C y «calentando», cuando lo normal es que cambie cada
pocos minutos. Las 11 órdenes de apagar de esa mañana (móvil, pulsador Zigbee y
otra cuenta) se aceptaron sin error, pero no llegaron al radiador: HA mostraba
«apagado» 50 ms y, en la lectura siguiente, la nube volvía a decir
«encendido». El ping a la estufa respondió todo el rato: lo colgado era su
conexión con la nube, y solo se arregló cortándole la luz (reconectó hacia las
09:20 y arrancó encendida, en el mismo modo).

**Arreglo.** Cada radiador puede tener en las opciones el relé por el que pasa
su corriente (en casa, un Sonoff ZBMINIR2 por radiador, de 10 A: 1500 W son
unos 6,5 A; tienen el «modo relé desacoplado», así que su pulsador solo avisa a
HA). Lógica en `rele.py`:

- Apagar (`set_hvac_mode(off)`, y por tanto `turn_off` y `toggle`): primero por
  la nube. Si da error, se corta el relé al momento. Si la acepta, a los
  `VERIFICAR` = 90 s se refresca y, si el radiador no consta apagado (o la nube
  no contesta), se corta el relé. Una orden nueva sobre ese radiador anula la
  comprobación.
- Si el relé no responde (p. ej. Zigbee2MQTT lo marca no disponible: le pasó a uno
  a las 14:37 de ese día, y contestó en cuanto se le pidió el estado),
  avisa y reintenta cada 60 s hasta 15 veces. HA ignora sin error las órdenes a
  entidades no disponibles, así que se comprueba el estado antes.
- **v0.8.1:** solo `unavailable` cuenta como «no responde». Justo tras
  reiniciar HA los Sonoff salen `unknown` hasta que informan (en casa, más de
  un minuto el 09/12), y la 0.8.0 no les mandaba la orden. Con `unknown` se
  manda igualmente.
- Encender (`heat` o un preset): si el relé está cortado, primero se cierra; el
  radiador arranca en su último estado. Si después la nube falla, error claro
  diciendo que ya tiene corriente.
- Con el relé cortado el termostato sale apagado (lo físico manda sobre la
  nube) y sigue disponible aunque fallen la nube o el ping: si no, no se podría
  volver a encender desde HA. Con relé y la nube caída también sigue
  disponible, para poder apagarlo. Al volver la corriente se olvidan los fallos
  de ping de cuando estaba cortado (`olvidar_ping`).
- Avisos: notificación persistente `cointra_corte_local_<id>` (se quita al
  devolver la corriente), `notify.send_message` a la entidad elegida y evento
  `cointra_corte_local`.

Los relés y la entidad `notify` van en `options` (`radiator_relays`,
`notify_entity`), solo si se configuran: una instalación sin relé queda igual
(simulada la actualización 0.7.5 → 0.8.0 sobre el mismo `.storage`: mismos
dispositivos, entidades y estados).

**Límites.** Una comprobación pendiente se pierde si HA se reinicia en esos 90 s.
Mientras el relé está cortado, la app de Cointra no puede encender el radiador.
No se detecta un radiador que deje de informar sin que nadie lo intente apagar
(se descartó un vigilante así en §4.6).

**Pruebas** (apartado «corte local por relé», con un relé de plantilla y la nube
simulada aceptando órdenes que no llegan): el caso de casa corta el relé y avisa;
apagado normal no lo toca; nube caída corta al momento y el termostato sigue
disponible (el radiador sin relé, como antes); relé que no responde avisa y
corta en cuanto vuelve; encender devuelve la corriente. 154 comprobaciones OK
en HA 2026.12.0 y 2026.11.0.

### 3.13. Corte por relé retirado: vuelta a la 0.7.5 (v0.8.2, 12/12/2026)

Decisión de Maxi tras los días 11 y 12/12. La nube volvió a fallar a ratos y
aplicaba las órdenes con minutos de retraso (la app daba las estufas por
«offline»), y el corte de §3.12 lo empeoró:

- cortó el relé de estufas **ya apagadas** al apagarlas otra vez con la nube
  caída (probablemente «Apaga estufas al armar», 11/12 09:11): quedaron sin
  corriente unas diez horas;
- a los 90 s cortaba aunque la orden llegara minutos después;
- HA mostraba «apagado» y en 50 ms otra vez «encendido»; al volver a pulsar, el
  `toggle` de los pulsadores veía el relé cortado como «apagado» y la
  **encendía**;
- en una estufa el relé volvió a «on» sin orden de HA entre 13 ms y 6 s después
  de cortarlo (enlace Zigbee flojo, sin confirmar).

La 0.8.2 es el código, las pruebas y el README de la 0.7.5 (f337643) sin más
cambio que el número de versión. Los relés se quitaron también de las opciones
de casa antes de instalarla. §3.12 queda como historia; `rele.py` sigue en el
historial de git (e00205b, d94c808) por si se retoma con otro diseño.

### 3.14. Órdenes pendientes: mostrar lo pedido y avisar si no llega (v0.9.0, 12/12/2026)

Tras retirar el corte por relé (§3.13), quedaban dos problemas del 9 y el
11-12/12, cuando la nube aceptaba las órdenes pero llegaban al radiador con
minutos de retraso (o no llegaban):

- **El estado bailaba.** Tras un PUT aceptado se parcheaba la caché, pero el
  refresco de justo después traía de la nube el valor viejo: HA mostraba
  «apagado» y a los 50 ms otra vez «encendido». Se volvía a pulsar, y con
  los pulsadores (`climate.toggle`) la segunda pulsación mandaba otra vez
  «apagar» (o, con el relé, encendía). Reproducido en las pruebas con la 0.8.2.
- **Nadie se enteraba** de que la orden no había llegado.

**Arreglo** (`pendientes.py`): cada orden aceptada queda pendiente por campo.
Mientras la nube no devuelva ese valor, y como mucho `ESPERA` = 300 s, HA
muestra el valor pedido encima de lo que diga la nube. Si la nube lo confirma,
se olvida (y se quita un aviso anterior de ese radiador). Si pasan los 5 min,
HA vuelve a mostrar lo que dice la nube y avisa con la notificación persistente
`cointra_orden_sin_aplicar_<id>` y, si en Configurar se elige una entidad
`notify` (`notify_entity` en `options`), también por ella. Una orden nueva del
mismo campo sustituye a la pendiente. El aviso dice que puede llegar más tarde:
5 min es una elección, no un límite medido de la nube.

Límites: las órdenes pendientes viven en memoria (un reinicio las olvida) y la
comprobación se hace en cada sondeo (60 s por defecto), así que el aviso llega
entre 5 y 6 min después de la orden.

Pruebas («órdenes pendientes»): con la 0.8.2 fallaban 6 comprobaciones del
caso de casa; con la 0.9.0, 150 OK en HA 2026.12.0 y 2026.11.0. Simulada la
actualización 0.8.2 → 0.9.0 sobre el mismo `.storage`: mismos dispositivos,
entidades y estados.

## 4. Decisiones de diseño no obvias

### 4.1. Migración de YAML (`configuration.yaml`) a `config_flow` con `ConfigEntry`

La integración se construyó primero con configuración por YAML
(`async_setup` + `CONFIG_SCHEMA`), que es más simple de implementar. Se
migró a `config_flow`/`ConfigEntry` porque:
- Home Assistant **solo agrupa entidades bajo un "Dispositivo"** (para que
  cada radiador aparezca como tarjeta de dispositivo con sus
  entidades agrupadas) cuando la integración usa config entries — con YAML
  puro las entidades quedan sueltas sin dispositivo asociado, por diseño
  de HA, no por un fallo de implementación.
- Permite reautenticación desde la UI (ver 4.2) sin tocar ficheros.
- Permite un asistente de configuración con pasos dinámicos (pedir la IP
  de cada radiador detectado, ver 4.4).

Al migrar, se encontraron y arreglaron dos errores de compatibilidad con
versiones recientes de HA core que no estaban documentados de forma obvia:
- `DataUpdateCoordinator.async_config_entry_first_refresh()` solo es
  válido si la integración tiene una config entry real (no aplica a setup
  YAML) — usar `async_refresh()` + comprobación manual de
  `last_update_success` en el caso YAML.
- `hass.helpers.discovery` (el atajo de acceso) está obsoleto en HA
  reciente; hay que importar `from homeassistant.helpers import discovery`
  directamente.
- En `OptionsFlow`, asignar `self.config_entry = config_entry` manualmente
  en `__init__` está obsoleto en versiones recientes de HA (rompía con un
  error 500 al abrir el formulario de opciones) — HA ahora inyecta
  `self.config_entry` automáticamente; no hay que asignarlo a mano.

### 4.2. Reautenticación (`async_step_reauth`) en vez de solo fallar

Se implementó el flujo estándar de reauth de HA (`ConfigEntryAuthFailed`
lanzado desde el coordinator cuando la API devuelve un error de
autenticación específico, `CointraAuthError`, distinto de un error de red
genérico `CointraApiError`) para que un cambio de contraseña en la cuenta
Cointra no deje la integración muerta silenciosamente — HA muestra un
aviso interactivo pidiendo la contraseña nueva, sin tener que borrar y
reconfigurar la integración desde cero.

### 4.3. Intervalo de refresco de la nube: 60s por defecto, configurable

Se dejó como opción configurable (no hardcodeado) porque el polling
constante contra un servidor de terceros no documentado tiene riesgo de
rate-limiting no conocido de antemano. 60s = ~1440 peticiones/día por
instalación, un valor conservador pero no se ha probado el límite real de
la API (no hay documentación oficial de rate limits).

### 4.4. Ping local independiente del ciclo de refresco de la nube, con debounce asimétrico

Dado que la nube no ofrece ninguna señal fiable de conectividad (sección
3.4), se implementó un ping ICMP local, programado con
`async_track_time_interval` cada 5 minutos, **desacoplado** del intervalo
de refresco de la nube (que puede cambiar sin afectar al ping).

**Debounce asimétrico** (decisión explícita tras discutirlo): para marcar
un radiador como offline se exigen **2 fallos de ping consecutivos**
(~10 min), para evitar falsos positivos por un hipo puntual de la red.
Pero para volver a marcarlo online basta con **un solo ping exitoso** —
no se aplica el mismo debounce a la recuperación, para que la vuelta a
disponible se detecte lo antes posible en el siguiente ciclo. Se añadió
además un botón manual "Comprobar disponibilidad ahora" por radiador
(plataforma `button`) para forzar un ping inmediato sin esperar el ciclo
de 5 min — útil justo después de reenchufar un radiador físicamente.

La IP de cada radiador es **opcional y por radiador**: se pide durante el
asistente de configuración inicial (tras validar credenciales, se listan
los radiadores reales de la cuenta y se pide su IP local por nombre), y
se puede editar después desde "Configurar" sin reinstalar. Un radiador sin
IP configurada simplemente no se pinga y se asume disponible salvo que la
nube diga lo contrario.

### 4.5. Diagnóstico de conectividad dividido en entidades separadas (nube vs. local), no un único sensor combinado

Primera versión: un solo `binary_sensor` "Error / Offline" mezclaba
`Err_Offline` de la API, código de error real, y resultado del ping, todo
en un único booleano. Se rediseñó a petición explícita, separando:
- `binary_sensor.servidor_cointra` — **único, a nivel de cuenta** (no
  repetido por radiador, porque la caída del servidor es un hecho
  compartido por todos los radiadores de la cuenta), agrupado bajo un
  dispositivo "virtual" que representa la cuenta cloud
  (`identifiers={(DOMAIN, entry.entry_id)}`).
- `binary_sensor.<radiador>_conexion_local` — uno por radiador, solo si
  tiene IP configurada, basado puramente en `ping_status`.
- `binary_sensor.<radiador>_error` — limpiado para reflejar solo errores
  reales de funcionamiento (`Error`/`ErrorList`), sin mezclar
  conectividad.

Motivo: permite ver de un vistazo **cuál de las dos cosas está fallando**
(nube vs. radiador concreto) en vez de un aviso genérico ambiguo. La
disponibilidad de `climate`/`switch`/`number` sigue combinando ambas
señales con AND (si falla cualquiera de las dos, la entidad pasa a
`unavailable`).

### 4.6. Se descartó explícitamente un watchdog de inactividad térmica (`TempActual` estancada) para inferir offline

Se llegó a implementar una versión que marcaba un radiador como
`InferredOffline` si `TempActual` no cambiaba durante 30 min estando
`Encendido`. **Se revirtió a petición explícita** tras cuestionar si
merecía la pena la complejidad: es una inferencia con riesgo real de
falsos positivos (una habitación ya en su temperatura objetivo puede tener
`TempActual` estable sin estar desconectada), arrastra estado en memoria
que se pierde en cada reinicio de HA, y además la primera implementación
tenía un bug real (no comprobaba `Encendido`, así que apagar un radiador a
propósito lo marcaba como "offline" a los 30 min). Se sustituyó por el
ping local (sección 4.4), que es una señal directa, no una inferencia.

### 4.7. Consumo: estimado localmente (potencia nominal × límite%), no vía el endpoint `/consumo`

Ver hallazgo del endpoint real en la sección 2. Se decidió explícitamente
**no usarlo** para consumo en tiempo real/acumulado, por:
- Ser un agregado retrospectivo (por horas/días), no una medición
  instantánea real.
- No estar claro con qué frecuencia se recalculan esos datos en el
  backend.
- Ser el endpoint menos usado de la app (pantalla secundaria de
  gráficas), mayor riesgo de quedar desactualizado o cambiar de forma sin
  aviso, como ya pasó con la ruta base entre versiones.

En su lugar: `sensor.<radiador>_potencia_estimada` calcula
`Potencia_nominal × (LimitePotencia / 100)` cuando `Calentando: true`, si
no `0 W`. Explícitamente etiquetado como estimación, no medición real
(atributo `nota` en el propio sensor). El consumo acumulado (kWh) se deja
a un Helper nativo de HA (Integral de Riemann + opcionalmente Utility
Meter) sobre ese sensor, replicando el mismo patrón ya usado en el
proyecto de la piscina (`bomba_calor_predictor`) en vez de reimplementar
integración numérica dentro del `custom_component`.

---

## 5. Limitaciones conocidas y pendientes

- **No hay forma de operar los radiadores en local.** El firmware
  (Espressif) solo habla con la nube de Ferroli tras el emparejamiento
  inicial. Se valoró reflashear con ESPHome/Tasmota como alternativa
  100% local, pero requiere abrir físicamente el radiador, localizar
  pines UART/GPIO0, y reimplementar desde cero el control del
  triac/relé y la lectura de temperatura — se dejó como posible proyecto
  aparte, no abordado.
- **El endpoint `/consumo` no se usa** (ver 4.7) — sigue sin confirmarse
  la unidad exacta de `ConsumoValle`/`ConsumoPico` (probablemente
  kWh, sin verificar con un valor distinto de cero).
- **Rate limits de la API reales, desconocidos** — no hay documentación
  oficial; el intervalo de 60s es una elección conservadora, no un límite
  confirmado.
- **La API puede volver a cambiar de ruta/formato sin aviso** (ya ha
  pasado una vez, `/APIGWR` → `/APIGW`). Si la integración deja de
  funcionar de golpe, el primer paso de diagnóstico es repetir la
  extracción del APK más reciente (`adb pull` desde el móvil, nunca de
  sitios de descarga de terceros) y grep sobre los bundles JS en
  `assets/public/*.js` para localizar `apiURL`/`ClientId`/nuevas rutas.
- **El "servidor Cointra" (`last_update_success`) depende de que
  cualquier excepción durante el refresh se propague correctamente** —
  se reforzó `api.py` para envolver también fallos de red puros
  (`aiohttp.ClientError`, timeouts) en `CointraApiError` con mensaje
  legible, no solo errores de aplicación con JSON `{"Message": ...}`.
- **Rangos válidos de `Brillo`/`DuracionBrillo`/`LimitePotencia` no
  verificados exhaustivamente contra la API real** — se basan en lo
  observado en el formulario Angular de la app oficial
  (`Brillo`: 0-100 ajustado tras prueba real del usuario a step=1;
  `DuracionBrillo`: 1-240s; `LimitePotencia`: 10-100%), no en una
  confirmación explícita de qué pasa si se manda un valor fuera de esos
  márgenes.
- **El logo oficial de Cointra no se usa como icono** (no hay relación
  oficial con la marca). Desde HA 2026.9 una integración custom puede traer
  su propio icono en `custom_components/<dominio>/brand/`, sin pasar por
  `home-assistant/brands`: desde la v0.7.0 lleva uno propio (un radiador con
  una llama, `docs/icono/generar.py`). El `icon.png`/`logo.png` que había en
  la raíz del repo no lo leía nadie: HACS no los usa y HA solo mira `brand/`.
- **Solo se usa la primera instalación de la cuenta** (`get_id_instalacion`).
  Una cuenta con dos instalaciones vería solo los radiadores de la primera.
- **Un radiador nuevo en la cuenta no aparece hasta recargar la
  integración** (o reiniciar HA): las entidades se crean al cargar.

---

## 6. Revisión al pasarla al estándar de las demás (v0.7.0, 05/10/2026)

Hasta la 0.6.2 el repo tenía el código y este documento, pero no pruebas,
ni icono que HA lea, ni diagnóstico, ni reconfigurar. Se puso al nivel de
Riego, Matrículas y Omada IP Groups. Primero se escribieron las pruebas
(`tests/test_cointra.py`: un HA real con una nube falsa en 127.0.0.1 que
imita §2 y §3) y se pasaron contra la 0.6.2: todos los fallos de §6.1
salieron en rojo antes de tocar el código. Entonces era HA 2026.9.4; desde la
v0.7.3 (§3.10) las pruebas usan **2026.11.0**, el de casa, y la integración
exige esa versión.

### 6.1. Fallos encontrados

1. **Un servidor caído pedía la contraseña.** Cualquier respuesta distinta
   de 200 en el login se tomaba como contraseña mala. La nube devuelve los
   5xx con el volcado de ASP.NET en JSON (§2), así que una caída justo al
   renovar el token lanzaba `ConfigEntryAuthFailed`: HA abría el aviso de
   reautenticar y **dejaba de actualizar** hasta volver a escribir la
   contraseña. Y el formulario de alta, con la nube caída, decía «Email o
   contraseña incorrectos». Ahora solo cuentan como credenciales rechazadas
   un 400/401/403 o un `error` de OAuth (`invalid_grant`…); lo demás es
   `CointraApiError` y la siguiente actualización lo reintenta.
   *Supuesto sin comprobar contra la nube real:* que una contraseña mala da
   HTTP 400 `invalid_grant`, lo estándar en OAuth/OWIN. Se comprueba en
   casa con Reconfigurar y una contraseña mala: tiene que decir «Email o
   contraseña incorrectos», no «No se ha podido conectar».
2. **Una IP mal escrita dejaba el radiador inservible.** Se guardaba
   cualquier texto; con `abc` el ping falla siempre y al segundo ping (unos
   5 min tras arrancar) el radiador pasa a «no disponible» y no se puede
   controlar. El alta y las
   opciones exigen ahora una IP válida (error `invalid_ip`).
3. **Guardar las opciones con la nube caída borraba todas las IPs.** Con la
   entrada sin cargar (`SETUP_RETRY`) el formulario no conoce los radiadores
   y no muestra sus campos; al guardar el intervalo, las IPs se reescribían
   como `{}`. Ahora lo que el formulario no muestra no se toca.
4. **El intervalo nuevo no se aplicaba si a la vez se cambiaba una IP.** Las
   opciones hacían dos actualizaciones (datos y luego opciones); la recarga
   que provocaba la primera quitaba el listener antes de la segunda, y la
   integración seguía con el intervalo antiguo hasta el siguiente reinicio.
   Ahora es un único `async_update_entry(data=…, options=…)`.
5. **`climate.turn_on` / `climate.turn_off` no funcionaban** (HA contesta que
   la entidad no los soporta): desde HA 2025.1 hay que declarar
   `ClimateEntityFeature.TURN_ON | TURN_OFF`.
6. **La temperatura se mandaba con «.0».** `set_temperature` enviaba
   `str(22.0)` = `"22.0"`; por §3.3 la nube descarta en silencio ese
   formato en los números, y la app (JavaScript) manda `"22"`. Ahora usa el
   mismo `formatear_valor` que `number.py`. *Ojo:* que `TempComfort` también
   descarte `"22.0"` se deduce de §3.3, no se ha visto en la nube real; en
   cualquier caso, `"22"` es exactamente lo que manda la app.
7. **Sin límite de tiempo por petición.** Valía el de la sesión de HA
   (5 min): un servidor colgado bloqueaba la actualización todo ese tiempo.
   Ahora `REQUEST_TIMEOUT = 30` s.
8. **Una respuesta con forma inesperada rompía con `KeyError`/`TypeError`**
   (instalación sin `datos.IdInstalacion`, radiadores que no vienen como
   lista) en vez de un `UpdateFailed` normal.
9. **El fallback de ping sin privilegios nunca funcionó** (§3.5).
10. La marca de prueba de HACS de la 0.6.1 (`updatetest-01`) seguía
    escribiéndose en el log en cada arranque.

### 6.2. Añadido para seguir el estándar

- `coordinator.py`, `entity.py` (dispositivo y disponibilidad comunes, que
  estaban copiados en las seis plataformas) y `diagnostics.py` (tapa el
  correo, la contraseña, las IPs, los nombres y los ids de los radiadores).
- Reconfigurar (cambiar la cuenta sin borrar la entrada ni sus entidades) y
  reauth con los helpers actuales de HA (`_get_reauth_entry`,
  `async_update_reload_and_abort`).
- Los radiadores cuelgan del dispositivo de la cuenta, con `via_device_id`
  (no `via_device`, obsoleto desde 2026.9). La cuenta pasa a dispositivo de
  tipo «servicio».
- Un radiador dado de baja en la app se puede eliminar desde HA
  (`async_remove_config_entry_device`).
- Dos radiadores con el mismo nombre ya no se pisan en los formularios.
- Icono propio en `brand/`; `manifest.json` con `documentation` e
  `issue_tracker` del repo, `codeowners` `@MaxiBass` e
  `integration_type: hub`.
- Se quitaron de este documento datos reales de la cuenta (el id de la
  instalación, el `idCia` y los nombres de las habitaciones). Siguen en el
  historial de git.

### 6.3. Identificadores y datos que no se deben cambiar

Las entidades de casa ya existen con estos `unique_id`; cambiarlos crearía
entidades nuevas y dejaría huérfanas las viejas (las pruebas lo comprueban):

- Por radiador: `cointra_{IdRadiador}_climate`,
  `cointra_{IdRadiador}_{TecladoBloqueado|VentanasAbiertas|ArranqueAdaptativo}`
  (switch), `cointra_{IdRadiador}_{Brillo|DuracionBrillo|LimitePotencia}`
  (number), `cointra_{IdRadiador}_potencia_estimada`,
  `cointra_{IdRadiador}_{calentando|error}` y, solo con IP,
  `cointra_{IdRadiador}_conexion_local` y `cointra_{IdRadiador}_ping_ahora`.
- De la cuenta: `cointra_{entry_id}_servidor`.
- Dispositivos: `(cointra, {IdRadiador})` cada radiador y
  `(cointra, {entry_id})` la cuenta.
- La entrada es la versión 1, con `data = {username, password,
  radiator_ips}` y `options = {update_interval}`; el `unique_id` es el
  correo en minúsculas. Cambiar esa forma obliga a escribir una migración.

---

## 7. Revisión de noviembre de 2026 (v0.7.4)

Revisión de las siete integraciones del 08/11/2026. Cada arreglo tiene su
prueba nueva en `tests/test_cointra.py`, y se comprobó que fallan con la
0.7.3 (copiada aparte) y pasan con la 0.7.4.

### 7.1. Varias renovaciones del token a la vez (crítico)

Al caducar el token (cada ~20 min), el sondeo y cualquier entidad que
escribiera a la vez entraban cada uno en `_ensure_token` y mandaban el
**mismo** `refresh_token`. La nube lo invalida al usarlo, así que solo el
primero refrescaba; los demás fallaban y hacían un login completo cada uno
(en la prueba: 5 peticiones → 1 refresco y 8 logins). Con la nube a medias,
un login fallido en ese momento podía acabar en un aviso de reautenticar.

Ahora hay un `asyncio.Lock` (`_token_lock`) y, dentro, se vuelve a mirar si
el token sigue caducado: quien esperaba lo encuentra ya renovado. Lo mismo
tras un 401: solo hace login el primero; los demás ven que el token ya no es
el rechazado y repiten con el nuevo. La caducidad se mide con
`time.monotonic()` (un cambio de hora no la adelanta ni la retrasa).

### 7.2. Errores al escribir y caché desfasada

- Un fallo de la nube al cambiar algo (termostato, interruptor, número)
  salía como `CointraApiError`, que HA muestra como «error inesperado» con
  traza. Ahora es un `HomeAssistantError` con el nombre del radiador:
  «La nube de Cointra no ha aceptado el cambio en «X»: …».
- `set_temperature` elige el campo según el modo de la caché, y el refresco
  tras escribir se agrupa (unos 10 s). Con `set_preset_mode` y
  `set_temperature` seguidos (una automatización, una escena), la
  temperatura se escribía en el campo del modo **anterior**. Ahora, tras
  cada PUT correcto, se aplica el cambio a la caché
  (`async_set_updated_data`) antes de pedir el refresco. De paso, HA
  muestra el valor nuevo al momento.

### 7.3. Modo programa («P»)

`MODE_TEMP_FIELD` no tenía «P» y caía en `TempComfort`: en programa, HA
enseñaba la consigna de confort como si fuera la actual, y cambiar la
temperatura escribía en confort. No se sabe qué campo usa la app en P (no
se miró en el APK): en programa la consigna la marca el horario, que alterna
entre confort y eco. Decisión: en P la consigna sale vacía y
`set_temperature` da `ServiceValidationError` («cambia antes a confort, eco,
antihielo o manual»), sin escribir nada. Si un día se averigua qué hace la
app, añadir el campo a `MODE_TEMP_FIELD`.

### 7.4. Nube: credenciales, compañía, 429/5xx

- **Solo `invalid_grant` / `invalid_client` son contraseña mala.** Antes
  también cualquier 400/401/403 en el login, y un 401 del servidor (sin ese
  campo) abría el aviso de reautenticar. Ahora es `CointraApiError` y se
  reintenta. Sigue sin comprobarse contra la nube real que una contraseña
  mala da `invalid_grant` (§6.1).
- **`company` se conserva** si un refresco no la trae: antes pasaba a 0 y
  los PUT siguientes iban con `idCia: 0`.
- **429 y 5xx aplazan el siguiente sondeo** (`UpdateFailed(retry_after=…)`):
  lo que diga `Retry-After`, o 300 s (429) y 120 s (5xx), con un máximo de
  una hora. Solo afecta a la siguiente consulta; luego vuelve al intervalo
  normal. No se ha visto nunca un 429 de esta nube (§5): es por si acaso.
- Las respuestas de la nube se recortan a 200 caracteres en mensajes y
  registro (un 5xx trae el volcado entero de ASP.NET).

### 7.5. Recargas, ping y menores

- **Opciones con `OptionsFlowWithReload`** y sin listener de actualización.
  Las IPs van en `data` (forma de la entrada, §6.3), así que si solo cambian
  las IPs el formulario pide la recarga él mismo; si cambia el intervalo,
  la hace HA. Una recarga en cada caso (lo comprueban las pruebas).
  Reconfigurar y reauth ya recargaban con `async_update_reload_and_abort`;
  el listener sobraba. Con HA 2026.11 no se llegó a ver la doble recarga
  (la prueba da 1 también con la 0.7.3), pero HA prohíbe mezclar el
  listener con `OptionsFlowWithReload`.
- `hass.data` → `entry.runtime_data`; `AddConfigEntryEntitiesCallback`.
- **El botón «Comprobar disponibilidad ahora» ya no suma fallos**: antes,
  pulsarlo dos veces con el radiador sin contestar lo daba por caído. Ahora
  un ping bueno lo recupera y uno malo no cuenta; eso lo decide el ping
  periódico.
- **Se recuerda el modo de ping que funciona**: sin permiso para el ping
  privilegiado, antes se probaba primero ese en cada ping (cada 5 min por
  radiador).
- La IP del radiador ya no sale en los INFO de «ahora está disponible» (el
  registro se comparte al pedir ayuda).
- «Error» no está disponible con la nube caída (era el de la última
  lectura), como ya decía el README.
- Categorías: interruptores y números en «Configuración»; «Error»,
  «Conexión local», «Servidor Cointra» y el botón de ping en
  «Diagnóstico». No cambian los `unique_id` ni los `entity_id`; sí que HA
  deja de ponerlos en los paneles automáticos (los de casa son a mano).
- Potencia estimada con `LimitePotencia` 0: 0 W (antes `or 100` lo tomaba
  como 100 %).
- `manifest.json`: `"loggers": ["icmplib"]`, para que el nivel de registro
  de la integración incluya el de la librería de ping.
- Las pruebas **fallan de verdad**: si falta Home Assistant en el venv es un
  fallo (antes se saltaban y decían «Todo OK»), y cada prueba termina con un
  `assert` de sus comprobaciones, así que también fallan con pytest.

---

## Nota de seguridad de una sesión paralela

Una segunda sesión que trabajó en esta misma integración registró que, en
algún momento de sus pruebas, se compartieron `access_token`/`refresh_token`
reales de la cuenta de Cointra dentro del chat. El token de acceso caduca
en ~20 min, pero si ese historial de chat quedó guardado en algún sitio
con el `refresh_token` visible, conviene cambiar la contraseña de la
cuenta de Cointra como precaución.
