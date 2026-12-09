"""Corte local por relé: apagar un radiador aunque la nube de Cointra falle.

Cada radiador puede tener un relé (un `switch` de HA, en casa un Sonoff
ZBMINIR2 por Zigbee) por el que pasa su corriente. Al apagar desde HA:

1. Se manda la orden por la nube, como siempre.
2. Si la nube da error, se corta el relé al momento.
3. Si la nube la acepta, se comprueba al cabo de `VERIFICAR` segundos que el
   radiador de verdad está apagado; si no (el 09/12/2026 la nube aceptaba la
   orden pero no llegaba al radiador, DECISIONES §3.12), se corta el relé.

Al encender, si el relé está cortado, primero se le devuelve la corriente.
Cada corte avisa con una notificación persistente, por el `notify` que se
elija en las opciones y con el evento `cointra_corte_local`.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from homeassistant.components import persistent_notification
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import CointraCoordinator

_LOGGER = logging.getLogger(__name__)

# Segundos tras una orden de apagado aceptada por la nube antes de comprobar
# que el radiador la ha recibido. Lo normal es que se refleje en segundos.
VERIFICAR = 90
# Si el relé no responde (p. ej. Zigbee2MQTT lo marca como no disponible
# porque no contestó a tiempo a su comprobación periódica), se reintenta.
REINTENTO = 60
REINTENTOS_MAX = 15

EVENTO = f"{DOMAIN}_corte_local"


class CorteLocal:
    """Relés de los radiadores y lo que hay pendiente de cada uno."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: CointraCoordinator,
        reles: dict[str, str],
        notificar: str | None,
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.reles = reles  # {IdRadiador: entity_id del switch}
        self.notificar = notificar  # entity_id de notify, o None
        self._pendientes: dict[str, asyncio.Task] = {}

    # ── Estado ───────────────────────────────────────────────────────

    def rele(self, rid: str) -> str | None:
        return self.reles.get(rid)

    def estado(self, rid: str) -> str | None:
        """«on», «off», «unavailable»… del relé, o None si no tiene o no existe."""
        if (entidad := self.rele(rid)) is None:
            return None
        estado = self.hass.states.get(entidad)
        return estado.state if estado else None

    def cortado(self, rid: str) -> bool:
        return self.estado(rid) == STATE_OFF

    # ── Órdenes ──────────────────────────────────────────────────────

    def cancelar(self, rid: str) -> None:
        """Una orden nueva anula la comprobación o los reintentos pendientes."""
        if (tarea := self._pendientes.pop(rid, None)) is not None:
            tarea.cancel()

    def vigilar_apagado(self, rid: str) -> None:
        """Tras un apagado aceptado por la nube, comprobar que se ha aplicado."""
        self.cancelar(rid)
        self._pendientes[rid] = self.hass.async_create_background_task(
            self._verificar(rid), f"{DOMAIN}_verificar_apagado_{rid}"
        )

    async def _verificar(self, rid: str) -> None:
        await asyncio.sleep(VERIFICAR)
        await self.coordinator.async_refresh()
        datos = (self.coordinator.data or {}).get(rid)
        if self.coordinator.last_update_success and datos and not datos.get("Encendido"):
            return
        self._pendientes.pop(rid, None)
        motivo = (
            "la nube de Cointra no responde"
            if not self.coordinator.last_update_success
            else "no ha confirmado el apagado: la nube aceptó la orden, pero no le ha llegado"
        )
        await self.cortar(rid, motivo)

    async def cortar(self, rid: str, motivo: str, intento: int = 1) -> None:
        """Corta la corriente del radiador. Si el relé no responde, reintenta."""
        self.cancelar(rid)
        entidad = self.rele(rid)
        nombre = self._nombre(rid)
        estado = self.estado(rid)
        if entidad is None:
            return
        if estado is None:
            await self._avisar(rid, f"No he podido apagar «{nombre}»: {motivo}, y el relé "
                               f"{entidad} no existe en Home Assistant.")
            return
        if estado == STATE_OFF:
            return
        # Solo «unavailable» es «no responde». «unknown» es lo normal justo
        # tras reiniciar HA, hasta que el Sonoff informa: se le manda la orden.
        if estado == STATE_UNAVAILABLE:
            if intento == 1:
                await self._avisar(
                    rid,
                    f"«{nombre}» sigue encendida: {motivo}, y su relé ({entidad}) no "
                    f"responde. Lo sigo intentando cada {REINTENTO} s durante "
                    f"{REINTENTO * REINTENTOS_MAX // 60} min.",
                )
            if intento >= REINTENTOS_MAX:
                await self._avisar(
                    rid,
                    f"No he podido cortar el relé de «{nombre}» ({entidad}). "
                    "Apágala a mano.",
                )
                return
            self._pendientes[rid] = self.hass.async_create_background_task(
                self._reintentar(rid, motivo, intento), f"{DOMAIN}_reintentar_corte_{rid}"
            )
            return
        await self.hass.services.async_call(
            "switch", "turn_off", {"entity_id": entidad}, blocking=True
        )
        _LOGGER.warning("Cointra: corte local de %s por el relé %s (%s)", rid, entidad, motivo)
        self.hass.bus.async_fire(EVENTO, {"radiador": rid, "rele": entidad, "motivo": motivo})
        await self._avisar(
            rid,
            f"He apagado «{nombre}» cortando su corriente con el relé, porque {motivo}. "
            "Al encenderla desde Home Assistant se le devuelve la corriente.",
        )
        self.coordinator.async_update_listeners()

    async def _reintentar(self, rid: str, motivo: str, intento: int) -> None:
        await asyncio.sleep(REINTENTO)
        self._pendientes.pop(rid, None)
        await self.cortar(rid, motivo, intento + 1)

    async def reponer(self, rid: str) -> None:
        """Devuelve la corriente antes de encender. El radiador arranca en su último estado."""
        self.cancelar(rid)
        entidad = self.rele(rid)
        estado = self.estado(rid)
        if entidad is None or estado == STATE_ON:
            return
        if estado is None or estado == STATE_UNAVAILABLE:
            raise HomeAssistantError(
                f"El relé de «{self._nombre(rid)}» ({entidad}) no responde: no puedo "
                "devolverle la corriente para encenderla"
            )
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": entidad}, blocking=True
        )
        persistent_notification.async_dismiss(self.hass, self._id_aviso(rid))
        self.coordinator.async_update_listeners()

    async def async_descargar(self) -> None:
        for rid in list(self._pendientes):
            self.cancelar(rid)

    # ── Avisos ───────────────────────────────────────────────────────

    def _nombre(self, rid: str) -> str:
        return ((self.coordinator.data or {}).get(rid) or {}).get("Nombre") or rid

    def _id_aviso(self, rid: str) -> str:
        return f"{DOMAIN}_corte_local_{rid}"

    async def _avisar(self, rid: str, mensaje: str) -> None:
        persistent_notification.async_create(
            self.hass, mensaje, title="Cointra: corte local", notification_id=self._id_aviso(rid)
        )
        if not self.notificar:
            return
        try:
            await self.hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": self.notificar, "message": mensaje, "title": "Cointra"},
                blocking=True,
            )
        except Exception:  # noqa: BLE001 - un aviso que falla no debe impedir el corte
            _LOGGER.warning("Cointra: no se pudo avisar por %s", self.notificar, exc_info=True)
