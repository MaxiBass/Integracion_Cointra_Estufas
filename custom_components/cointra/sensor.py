"""Plataforma sensor para los radiadores Cointra.

Expone la potencia instantánea ESTIMADA de cada radiador (no medida por
hardware, ya que la API de Cointra no reporta consumo en tiempo real):
Potencia nominal × LimitePotencia% si está calentando, si no 0 W.

Para el consumo ACUMULADO (kWh), añade un Helper "Integral de Riemann"
en Home Assistant sobre este sensor de potencia (ver DECISIONES §4.7).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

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
        CointraPotenciaEstimadaSensor(coordinator, radiador_id)
        for radiador_id in coordinator.data.keys()
    ]
    async_add_entities(entities)


class CointraPotenciaEstimadaSensor(CointraRadiadorEntity, SensorEntity):
    """Potencia instantánea estimada, no medida (la API no da consumo real)."""

    _attr_name = "Potencia estimada"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:flash-outline"

    def __init__(self, coordinator, radiador_id: str):
        super().__init__(coordinator, radiador_id)
        self._attr_unique_id = f"cointra_{radiador_id}_potencia_estimada"

    @property
    def native_value(self) -> float:
        if not self._calentando:
            return 0.0
        potencia_nominal = self._data.get("Potencia", 0) or 0
        # Un límite de 0 es 0 W, no el 100 %; solo sin dato se supone 100.
        limite_pct = self._data.get("LimitePotencia")
        if limite_pct is None:
            limite_pct = 100
        return round(potencia_nominal * (limite_pct / 100), 1)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "potencia_nominal_w": self._data.get("Potencia", 0),
            "limite_potencia_pct": self._data.get("LimitePotencia", 100),
            "nota": "Estimación basada en potencia nominal, no una medición real",
        }
