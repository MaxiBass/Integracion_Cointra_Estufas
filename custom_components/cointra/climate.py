"""Plataforma climate para los radiadores Cointra."""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import formatear_valor
from .const import MODE_TEMP_FIELD, MODE_TO_PRESET, PRESET_TO_MODE
from .entity import CointraRadiadorEntity

if TYPE_CHECKING:
    from . import CointraConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CointraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities = [
        CointraRadiador(coordinator, radiador_id)
        for radiador_id in coordinator.data.keys()
    ]
    async_add_entities(entities)


class CointraRadiador(CointraRadiadorEntity, ClimateEntity):
    """Representa un radiador Cointra como entidad climate."""

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_preset_modes = ["comfort", "eco", "antifrost", "program", "manual"]
    # Siguen sin `native_` en HA 2026.11 (comprobado en climate/entity.py):
    # solo las temperaturas de abajo cambiaron de nombre (DECISIONES §3.10).
    # TURN_ON / TURN_OFF: sin ellos HA no registra climate.turn_on/turn_off
    # para la entidad (desde 2025.1 ya no los da por buenos solo por tener
    # los modos heat y off).
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = 7
    _attr_max_temp = 30
    _attr_target_temperature_step = 0.5
    _attr_name = None  # usa el nombre del dispositivo tal cual
    _attr_icon = "mdi:heating-coil"

    def __init__(self, coordinator, radiador_id: str):
        super().__init__(coordinator, radiador_id)
        self._attr_unique_id = f"cointra_{radiador_id}_climate"

    # ── Corte local por relé (rele.py, DECISIONES §3.12) ───────────────

    @property
    def _corte(self):
        corte = self.coordinator.corte
        return corte if corte is not None and corte.rele(self._radiador_id) else None

    @property
    def _cortado(self) -> bool:
        """El relé está abierto: el radiador está sin corriente, diga lo que diga la nube."""
        return self._corte is not None and self._corte.cortado(self._radiador_id)

    @property
    def _encendido(self) -> bool:
        return bool(self._data.get("Encendido")) and not self._cortado

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._corte is not None:
            # Que el termostato cambie en cuanto se abre o se cierra el relé.
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._corte.rele(self._radiador_id)], self._rele_cambiado
                )
            )

    @callback
    def _rele_cambiado(self, event: Event[EventStateChangedData]) -> None:
        nuevo = event.data["new_state"]
        if nuevo is not None and nuevo.state == "on":
            # Vuelve la corriente (desde aquí o a mano): los fallos de ping
            # de cuando estaba cortado ya no cuentan.
            self.coordinator.olvidar_ping(self._radiador_id)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        if self._corte is None:
            return super().available
        # Con relé se puede apagar aunque la nube o el ping fallen: es justo
        # para lo que está. Cortado, el ping falla porque no tiene corriente.
        if not self._data:
            return False
        if self._cortado:
            return True
        return self.coordinator.ping_status.get(self._radiador_id, True)

    @property
    def extra_state_attributes(self) -> dict | None:
        if self._corte is None:
            return None
        return {"rele": self._corte.rele(self._radiador_id), "corte_local": self._cortado}

    async def _async_apagar(self) -> None:
        corte = self._corte
        if corte is None:
            await self._async_escribir([{"Campo": "Encendido", "Valor": "false"}])
            return
        corte.cancelar(self._radiador_id)
        try:
            await self._async_escribir([{"Campo": "Encendido", "Valor": "false"}])
        except HomeAssistantError as err:
            # La nube no ha aceptado la orden: se corta ya.
            await corte.cortar(self._radiador_id, f"la nube de Cointra no ha aceptado la orden ({err})")
            return
        corte.vigilar_apagado(self._radiador_id)

    async def _async_encender(self, cambios: list[dict[str, str]]) -> None:
        corte = self._corte
        if corte is not None:
            # Primero la corriente: el radiador arranca en su último estado.
            await corte.reponer(self._radiador_id)
        try:
            await self._async_escribir(cambios)
        except HomeAssistantError as err:
            if corte is None:
                raise
            raise HomeAssistantError(
                f"{err}. Le he devuelto la corriente con el relé: arrancará en el "
                "último estado que tenía"
            ) from err

    @property
    def native_current_temperature(self):
        # Apagado, la nube deja TempActual congelado en la última medida (en
        # casa, semanas en el mismo valor): mejor ninguno que uno falso
        # (DECISIONES §3.8).
        if not self._encendido:
            return None
        return self._data.get("TempActual")

    @property
    def hvac_mode(self):
        return HVACMode.HEAT if self._encendido else HVACMode.OFF

    @property
    def hvac_action(self):
        if not self._encendido:
            return HVACAction.OFF
        return HVACAction.HEATING if self._calentando else HVACAction.IDLE

    @property
    def preset_mode(self):
        modo = self._data.get("IdModoActual", "C")
        return MODE_TO_PRESET.get(modo, "comfort")

    @property
    def native_target_temperature(self):
        # En programa («P») no hay una consigna fija: la marca el horario.
        campo = MODE_TEMP_FIELD.get(self._data.get("IdModoActual", "C"))
        return self._data.get(campo) if campo else None

    async def async_set_hvac_mode(self, hvac_mode: str) -> None:
        if hvac_mode == HVACMode.HEAT:
            await self._async_encender([{"Campo": "Encendido", "Valor": "true"}])
        else:
            await self._async_apagar()

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        modo = PRESET_TO_MODE.get(preset_mode, "C")
        await self._async_encender(
            [
                {"Campo": "IdModoActual", "Valor": modo},
                {"Campo": "Encendido", "Valor": "true"},
            ]
        )

    async def async_set_temperature(self, **kwargs) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        # La caché ya tiene el modo recién elegido (ver _async_escribir).
        campo = MODE_TEMP_FIELD.get(self._data.get("IdModoActual", "C"))
        if campo is None:
            raise ServiceValidationError(
                "En modo programa la temperatura la marca el horario de la app de "
                "Cointra; cambia antes a confort, eco, antihielo o manual"
            )
        await self._async_escribir([{"Campo": campo, "Valor": formatear_valor(temperature)}])
