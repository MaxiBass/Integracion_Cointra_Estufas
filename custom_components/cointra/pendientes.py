"""Órdenes que la nube ha aceptado pero que el radiador aún no ha aplicado.

La nube de Cointra contesta «200» al momento, pero el radiador puede tardar
minutos en recibir la orden (el 11-12/12/2026 la app los daba por «offline» y
las órdenes llegaban con retraso, DECISIONES §3.14). Hasta la 0.8.2, el
refresco que sigue a cada orden traía el valor viejo y HA mostraba «apagado»
y a los 50 ms otra vez «encendido»; al volver a pulsar, los pulsadores
(`climate.toggle`) acababan haciendo lo contrario de lo que se quería.

Ahora, tras una orden aceptada:

- mientras la nube no la confirme, y como mucho `ESPERA` segundos, HA muestra
  el valor pedido en vez del de la nube;
- si la nube la confirma, se olvida;
- si pasa la espera sin confirmarse, HA vuelve a mostrar lo que dice la nube
  y avisa (notificación persistente y, si está configurada, la entidad
  `notify` de las opciones).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Segundos que se muestra el valor pedido sin que la nube lo confirme.
ESPERA = 300


def _iguales(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 0.01
    return a == b


def _describir(campo: str, valor: Any) -> str:
    if campo == "Encendido":
        return "apagar" if valor is False else "encender"
    if campo == "IdModoActual":
        return "cambiar de modo"
    if campo.startswith("Temp"):
        return f"poner la temperatura a {valor} °C"
    return f"cambiar «{campo}» a {valor}"


class OrdenesPendientes:
    """Por radiador: {campo: (valor pedido, hasta cuándo se muestra)}."""

    def __init__(self, hass: HomeAssistant, notificar: str | None) -> None:
        self.hass = hass
        self.notificar = notificar
        self._pendientes: dict[str, dict[str, tuple[Any, float]]] = {}

    def registrar(self, rid: str, valores: dict[str, Any]) -> None:
        """Tras un PUT aceptado. Una orden nueva sustituye a la anterior del mismo campo."""
        hasta = time.monotonic() + ESPERA
        self._pendientes.setdefault(rid, {}).update(
            {campo: (valor, hasta) for campo, valor in valores.items()}
        )

    def resumen(self) -> dict[str, dict[str, Any]]:
        """Para el diagnóstico: valor pedido y segundos que le quedan."""
        ahora = time.monotonic()
        return {
            rid: {campo: {"valor": v, "quedan_s": round(h - ahora)} for campo, (v, h) in campos.items()}
            for rid, campos in self._pendientes.items()
        }

    def aplicar(self, datos: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Encima de lo que da la nube, el valor pedido mientras esté pendiente."""
        ahora = time.monotonic()
        resultado = dict(datos)
        for rid in list(self._pendientes):
            campos = self._pendientes[rid]
            radiador = datos.get(rid)
            if radiador is None:
                del self._pendientes[rid]
                continue
            encima: dict[str, Any] = {}
            caducadas: list[tuple[str, Any]] = []
            for campo, (valor, hasta) in list(campos.items()):
                if _iguales(radiador.get(campo), valor):
                    del campos[campo]  # confirmada
                    persistent_notification.async_dismiss(
                        self.hass, f"{DOMAIN}_orden_sin_aplicar_{rid}"
                    )
                elif ahora < hasta:
                    encima[campo] = valor
                else:
                    del campos[campo]
                    caducadas.append((campo, valor))
            if not campos:
                del self._pendientes[rid]
            if encima:
                resultado[rid] = {**radiador, **encima}
            if caducadas:
                self._avisar(rid, radiador, caducadas)
        return resultado

    def _avisar(self, rid: str, radiador: dict[str, Any], caducadas: list[tuple[str, Any]]) -> None:
        nombre = radiador.get("Nombre") or rid
        que = " y ".join(_describir(c, v) for c, v in caducadas)
        minutos = round(ESPERA / 60)
        mensaje = (
            f"«{nombre}» no ha recibido la orden de {que}: la nube de Cointra la "
            f"aceptó hace {minutos} min, pero sigue sin aplicarse. Puede que la "
            "nube vaya con retraso y llegue más tarde; Home Assistant muestra ya "
            "lo que dice la nube."
        )
        _LOGGER.warning("Cointra: %s", mensaje)
        persistent_notification.async_create(
            self.hass, mensaje, title="Cointra: orden sin aplicar",
            notification_id=f"{DOMAIN}_orden_sin_aplicar_{rid}",
        )
        if self.notificar:
            self.hass.async_create_background_task(
                self._notify(mensaje), f"{DOMAIN}_aviso_orden_{rid}"
            )

    async def _notify(self, mensaje: str) -> None:
        try:
            await self.hass.services.async_call(
                "notify", "send_message",
                {"entity_id": self.notificar, "message": mensaje, "title": "Cointra"},
                blocking=True,
            )
        except Exception:  # noqa: BLE001 - un aviso que falla no debe romper la actualización
            _LOGGER.warning("Cointra: no se pudo avisar por %s", self.notificar, exc_info=True)
