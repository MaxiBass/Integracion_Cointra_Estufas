"""Plataforma climate para los radiadores Cointra."""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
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

    @property
    def native_current_temperature(self):
        # Apagado, la nube deja TempActual congelado en la última medida (en
        # casa, semanas en el mismo valor): mejor ninguno que uno falso
        # (DECISIONES §3.8).
        if not self._data.get("Encendido"):
            return None
        return self._data.get("TempActual")

    @property
    def hvac_mode(self):
        return HVACMode.HEAT if self._data.get("Encendido") else HVACMode.OFF

    @property
    def hvac_action(self):
        if not self._data.get("Encendido"):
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
        encendido = "true" if hvac_mode == HVACMode.HEAT else "false"
        await self._async_escribir([{"Campo": "Encendido", "Valor": encendido}])

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        modo = PRESET_TO_MODE.get(preset_mode, "C")
        await self._async_escribir(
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
