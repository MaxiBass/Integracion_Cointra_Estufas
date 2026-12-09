"""Constantes para la integración Cointra Electric."""
from datetime import timedelta

DOMAIN = "cointra"

API_BASE = "https://gateway.grupoferroli.es/APIGW"
CLIENT_ID = "AppCointra"

MANUFACTURER = "Ferroli / Cointra"
MODEL_RADIADOR = "Radiador WIFI"
MODEL_CUENTA = "Cuenta cloud"

# Límite de cada petición a la nube. Sin él valdría el de la sesión de HA
# (5 minutos): un servidor que no contesta dejaría colgada la actualización.
REQUEST_TIMEOUT = 30  # segundos

# Espera antes del siguiente sondeo si la nube contesta 429 o 5xx sin decir
# cuánto (Retry-After), y máximo aunque lo diga.
RETRY_AFTER_429 = 300  # segundos
RETRY_AFTER_5XX = 120  # segundos
RETRY_AFTER_MAX = 3600  # segundos

CONF_UPDATE_INTERVAL = "update_interval"
DEFAULT_UPDATE_INTERVAL = 60  # segundos, refresco contra la nube de Cointra
MIN_UPDATE_INTERVAL = 15  # por debajo de esto se arriesga rate-limit/bloqueo de cuenta

CONF_RADIATOR_IPS = "radiator_ips"  # dict {IdRadiador: "192.168.x.x"}
# Opciones del corte local (rele.py): relé de cada radiador y a quién avisar.
CONF_RADIATOR_RELAYS = "radiator_relays"  # dict {IdRadiador: "switch.x"}
CONF_NOTIFY = "notify_entity"  # entity_id de notify, opcional
SUFIJO_RELE = " · relé"  # campo del formulario: «<radiador> · relé»

PING_INTERVAL = timedelta(minutes=5)
PING_TIMEOUT_SECONDS = 2
PING_FAIL_THRESHOLD = 2  # fallos consecutivos para marcar offline (debounce);
                         # para volver a "online" basta 1 solo ping exitoso

# IdModoActual (Cointra) <-> preset_mode (Home Assistant)
MODE_TO_PRESET = {
    "C": "comfort",
    "E": "eco",
    "A": "antifrost",
    "P": "program",
    "M": "manual",
}
PRESET_TO_MODE = {v: k for k, v in MODE_TO_PRESET.items()}

# Qué campo de temperatura corresponde a cada modo. El modo programa («P»)
# no tiene uno propio: la consigna la marca el horario de la app (que alterna
# entre confort y eco), así que en P no se muestra ni se cambia la
# temperatura desde HA (DECISIONES §7.3).
MODE_TEMP_FIELD = {
    "C": "TempComfort",
    "E": "TempEco",
    "A": "TempAntiFrost",
    "M": "TempForzado",
}
