"""Integración Cointra Electric para Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import CointraApiClient
from .const import (
    CONF_NOTIFY,
    CONF_RADIATOR_IPS,
    CONF_RADIATOR_RELAYS,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    PING_INTERVAL,
)
from .coordinator import CointraCoordinator
from .entity import cuenta_device_info
from .rele import CorteLocal

type CointraConfigEntry = ConfigEntry[CointraCoordinator]

PLATFORMS = [Platform.CLIMATE, Platform.SWITCH, Platform.NUMBER, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: CointraConfigEntry) -> bool:
    """Configura la integración a partir de una config entry (UI)."""
    session = async_get_clientsession(hass)
    api = CointraApiClient(
        session, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    )

    update_interval = entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
    radiator_ips = entry.data.get(CONF_RADIATOR_IPS, {})

    coordinator = CointraCoordinator(hass, entry, api, update_interval, radiator_ips)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    coordinator.corte = CorteLocal(
        hass,
        coordinator,
        dict(entry.options.get(CONF_RADIATOR_RELAYS, {})),
        entry.options.get(CONF_NOTIFY) or None,
    )
    entry.async_on_unload(coordinator.corte.async_descargar)

    # Sin listener de actualización: las opciones recargan solas
    # (OptionsFlowWithReload) y reconfigurar/reauth también
    # (async_update_reload_and_abort). Con el listener, recargaba dos veces.

    # Primer ping inmediato para no esperar 5 min a tener disponibilidad real,
    # y después uno periódico cada PING_INTERVAL.
    await coordinator.async_ping_all()
    entry.async_on_unload(
        async_track_time_interval(hass, coordinator.async_ping_all, PING_INTERVAL)
    )

    # El dispositivo de la cuenta tiene que existir antes que las entidades:
    # los radiadores cuelgan de él (via_device_id, ver entity.py). Se pasa el
    # DeviceInfo tal cual: desde HA 2026.12 desempaquetarlo (**info) está
    # obsoleto, porque es una dataclass (DECISIONES §3.11).
    dr.async_get(hass).async_get_or_create_from_info(
        config_entry_id=entry.entry_id, device_info=cuenta_device_info(entry)
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: CointraConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Deja eliminar desde HA el dispositivo de un radiador que ya no está en la cuenta.

    Sin esto, un radiador dado de baja en la app dejaría su dispositivo y sus
    entidades como «no disponibles» sin forma de quitarlos.
    """
    coordinator: CointraCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return False
    vivos = {(DOMAIN, entry.entry_id)} | {(DOMAIN, rid) for rid in coordinator.data or {}}
    return not device.identifiers & vivos


async def async_unload_entry(hass: HomeAssistant, entry: CointraConfigEntry) -> bool:
    """Descarga la integración (HA borra `runtime_data`)."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
