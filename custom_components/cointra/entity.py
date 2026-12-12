"""DeviceInfo y entidad base: cada radiador es un dispositivo, y todos cuelgan
del dispositivo de la cuenta de Cointra."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import CointraApiError
from .const import DOMAIN, MANUFACTURER, MODEL_CUENTA, MODEL_RADIADOR
from .coordinator import CointraCoordinator


def cuenta_device_info(entry: ConfigEntry) -> DeviceInfo:
    """El dispositivo «virtual» de la cuenta: aloja «Servidor Cointra» y es el padre de los radiadores."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"Cointra Electric ({entry.data.get(CONF_USERNAME, 'cuenta')})",
        manufacturer=MANUFACTURER,
        model=MODEL_CUENTA,
        entry_type=DeviceEntryType.SERVICE,
    )


class CointraRadiadorEntity(CoordinatorEntity[CointraCoordinator]):
    """Base de las entidades de un radiador: dispositivo y disponibilidad comunes."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: CointraCoordinator, radiador_id: str) -> None:
        super().__init__(coordinator)
        self._radiador_id = radiador_id

    @property
    def _data(self) -> dict:
        return self.coordinator.data.get(self._radiador_id, {})

    @property
    def device_info(self) -> DeviceInfo:
        entry = self.coordinator.config_entry
        # Desde HA 2026.9 el dispositivo padre se indica por su id en el
        # registro (via_device_id) y no por su identificador (via_device, que
        # deja de funcionar en 2027.8). El de la cuenta lo registra
        # async_setup_entry antes de crear ninguna entidad.
        return DeviceInfo(
            identifiers={(DOMAIN, self._radiador_id)},
            name=self._data.get("Nombre", self._radiador_id),
            manufacturer=MANUFACTURER,
            model=self._data.get("Tipo", MODEL_RADIADOR),
            sw_version=self._data.get("Software"),
            via_device_id=dr.async_get_device_id_by_identifier(
                self.hass, (DOMAIN, entry.entry_id), config_entry_id=entry.entry_id
            ),
        )

    @property
    def _calentando(self) -> bool:
        """Si la resistencia está activa. Apagado, la nube deja `Calentando`
        como estaba al apagar (igual que `TempActual`, DECISIONES §3.8 y
        §3.9), así que solo cuenta con el radiador encendido."""
        return bool(self._data.get("Encendido") and self._data.get("Calentando"))

    @property
    def available(self) -> bool:
        # La nube y el radiador son dos señales independientes (DECISIONES
        # §3.6): si falla cualquiera, la entidad no está disponible.
        if not self.coordinator.last_update_success:
            return False
        if not self._data:
            return False
        return self.coordinator.ping_status.get(self._radiador_id, True)

    async def _async_escribir(self, cambios: list[dict[str, str]]) -> None:
        """Manda los cambios a la nube y los refleja ya en la caché.

        - Un fallo de la nube sale como un error claro en HA, no como una
          traza de «error inesperado».
        - Tras un PUT correcto se parchea la caché al momento: el refresco
          agrupa las peticiones (unos 10 s), y hasta entonces la caché tenía
          el valor viejo. Así, `set_preset_mode` seguido de `set_temperature`
          escribía la temperatura en el campo del modo anterior.
        """
        try:
            await self.coordinator.api.set_radiador(self._radiador_id, cambios)
        except CointraApiError as err:
            nombre = self._data.get("Nombre") or self._radiador_id
            raise HomeAssistantError(
                f"La nube de Cointra no ha aceptado el cambio en «{nombre}»: {err}"
            ) from err

        parche = {c["Campo"]: _valor_de_cache(c["Valor"]) for c in cambios}
        # Hasta que la nube lo confirme (o pasen unos minutos), se muestra lo
        # pedido: el refresco de justo después suele traer aún el valor viejo
        # (pendientes.py, DECISIONES §3.14).
        self.coordinator.ordenes.registrar(self._radiador_id, parche)
        datos = dict(self.coordinator.data or {})
        if self._radiador_id in datos:
            datos[self._radiador_id] = {**datos[self._radiador_id], **parche}
            self.coordinator.async_set_updated_data(datos)
        await self.coordinator.async_request_refresh()


def _valor_de_cache(valor: str) -> Any:
    """El valor que mandamos («true», «22», «17.5», «E») como lo da la nube."""
    if valor in ("true", "false"):
        return valor == "true"
    for tipo in (int, float):
        try:
            return tipo(valor)
        except ValueError:
            pass
    return valor
