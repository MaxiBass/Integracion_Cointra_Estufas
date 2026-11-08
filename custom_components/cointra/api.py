"""Cliente API para la nube de Cointra Electric (gateway.grupoferroli.es)."""
import asyncio
import logging
import time

import aiohttp

from .const import API_BASE, CLIENT_ID, REQUEST_TIMEOUT

_LOGGER = logging.getLogger(__name__)

# Un login rechazado por usuario/contraseña es el `error` de OAuth
# `invalid_grant` (o `invalid_client`). Cualquier otra cosa —un 5xx con el
# volcado de ASP.NET en JSON, un 404, un 429, un 401 sin ese campo— es el
# servidor, no la contraseña: confundirlas lanzaba un reauth (y paraba las
# actualizaciones) en cada caída de la nube.
_ERRORES_CREDENCIALES = ("invalid_grant", "invalid_client")

# Lo que se escribe de una respuesta en mensajes y registro: la nube devuelve
# los 5xx con el volcado entero de ASP.NET.
_MAX_TEXTO = 200


class CointraApiError(Exception):
    """Error genérico de la API de Cointra.

    `status` es el HTTP de la respuesta, si la hubo; `retry_after`, los
    segundos que pide esperar la nube (cabecera Retry-After), si los pide.
    """

    def __init__(self, mensaje: str, status: int | None = None, retry_after: float | None = None) -> None:
        super().__init__(mensaje)
        self.status = status
        self.retry_after = retry_after


class CointraAuthError(CointraApiError):
    """Error de autenticación."""


def formatear_valor(valor) -> str:
    """El valor tal como lo escribe la app (JavaScript): 22.0 → "22", 22.5 → "22.5".

    La nube contesta 200 y descarta en silencio un número con ".0"
    (DECISIONES §3.3), así que los enteros van siempre sin decimales.
    """
    numero = float(valor)
    return str(int(numero)) if numero.is_integer() else str(numero)


def recortar(valor) -> str:
    """Una respuesta de la nube, cortada para mensajes y registro."""
    texto = str(valor)
    return texto if len(texto) <= _MAX_TEXTO else texto[:_MAX_TEXTO] + "…"


def _son_credenciales_rechazadas(payload) -> bool:
    return isinstance(payload, dict) and payload.get("error") in _ERRORES_CREDENCIALES


def _retry_after(resp: aiohttp.ClientResponse) -> float | None:
    """Segundos de la cabecera Retry-After (solo la forma en segundos)."""
    valor = resp.headers.get("Retry-After")
    try:
        return max(0.0, float(valor)) if valor is not None else None
    except ValueError:
        return None


async def _parse_json(resp: aiohttp.ClientResponse):
    """Decodifica el cuerpo JSON de una respuesta, envolviendo cuerpos vacíos/no-JSON."""
    try:
        return await resp.json(content_type=None)
    except (aiohttp.ContentTypeError, ValueError) as err:
        raise CointraApiError(
            f"Respuesta no válida del servidor de Cointra (HTTP {resp.status}): {err}",
            status=resp.status,
            retry_after=_retry_after(resp),
        ) from err


def _sin_conexion(err: Exception) -> CointraApiError:
    return CointraApiError(f"No se pudo conectar con el servidor de Cointra: {err!r}")


class CointraApiClient:
    """Encapsula login, refresco de token y llamadas a la API de Cointra."""

    def __init__(self, session: aiohttp.ClientSession, username: str, password: str):
        self._session = session
        self._username = username
        self._password = password

        self._access_token: str | None = None
        self._refresh_token: str | None = None
        # Reloj monótono: un cambio de hora del sistema no adelanta ni
        # retrasa la caducidad.
        self._token_expires_at: float = 0
        self.id_cia: int | None = None
        self.id_user: str | None = None
        # Renovar el token, de uno en uno. Al caducar, el sondeo y varias
        # entidades pedían token a la vez: cada uno renovaba con el mismo
        # refresh_token, la nube invalida el usado, y los demás acababan en
        # un login completo (o en un reauth si coincidía con un fallo).
        self._token_lock = asyncio.Lock()

    async def _post_token(self, data: dict) -> tuple[int, object]:
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
        try:
            async with self._session.post(f"{API_BASE}/token", data=data, timeout=timeout) as resp:
                return resp.status, await _parse_json(resp)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise _sin_conexion(err) from err

    async def _login(self) -> None:
        status, payload = await self._post_token(
            {
                "grant_type": "password",
                "username": self._username,
                "password": self._password,
                "client_id": CLIENT_ID,
            }
        )
        if status != 200 or not isinstance(payload, dict) or "access_token" not in payload:
            if _son_credenciales_rechazadas(payload):
                raise CointraAuthError(f"Login rechazado (HTTP {status}): {recortar(payload)}", status=status)
            raise CointraApiError(
                f"El servidor de Cointra falló en el login (HTTP {status}): {recortar(payload)}",
                status=status,
            )
        self._store_tokens(payload)

    async def _refresh(self) -> None:
        if not self._refresh_token:
            await self._login()
            return
        status, payload = await self._post_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": self._refresh_token,
                "client_id": CLIENT_ID,
            }
        )
        if status != 200 or not isinstance(payload, dict) or "access_token" not in payload:
            _LOGGER.debug("Refresh falló, reintentando login completo: %s", recortar(payload))
            await self._login()
            return
        self._store_tokens(payload)

    def _store_tokens(self, payload: dict) -> None:
        self._access_token = payload["access_token"]
        self._refresh_token = payload.get("refresh_token", self._refresh_token)
        expires_in = int(payload.get("expires_in", 1100))
        # Nos damos un margen de 60s antes de la expiración real
        self._token_expires_at = time.monotonic() + expires_in - 60
        # Si un refresco no trae la compañía, se conserva la anterior: con 0,
        # el PUT iría con idCia 0.
        if payload.get("company"):
            self.id_cia = int(payload["company"])
        if payload.get("idUser"):
            self.id_user = payload["idUser"]

    def _token_vigente(self) -> bool:
        return bool(self._access_token) and time.monotonic() < self._token_expires_at

    async def _ensure_token(self) -> None:
        if self._token_vigente():
            return
        async with self._token_lock:
            # Quien esperaba al candado lo encuentra ya renovado por otro.
            if self._token_vigente():
                return
            if self._access_token:
                await self._refresh()
            else:
                await self._login()

    async def _relogin(self, rechazado: str | None) -> None:
        """Login nuevo tras un 401, salvo que otro lo haya hecho ya."""
        async with self._token_lock:
            if self._access_token == rechazado:
                await self._login()

    async def _send(self, method: str, url: str, headers: dict, **kwargs) -> tuple[int, object, float | None]:
        """Una petición. En un 401 no se lee el cuerpo: puede venir vacío o no ser JSON."""
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
        async with self._session.request(
            method, url, headers=headers, timeout=timeout, **kwargs
        ) as resp:
            if resp.status == 401:
                return 401, None, None
            return resp.status, await _parse_json(resp), _retry_after(resp)

    async def _authed_request(self, method: str, url: str, **kwargs):
        await self._ensure_token()
        headers = kwargs.pop("headers", {})
        headers["Accept"] = "application/json"

        try:
            token = self._access_token
            headers["Authorization"] = f"Bearer {token}"
            status, payload, espera = await self._send(method, url, headers, **kwargs)
            if status == 401:
                # Token rechazado a mitad de camino: reintenta una vez tras login
                await self._relogin(token)
                headers["Authorization"] = f"Bearer {self._access_token}"
                status, payload, espera = await self._send(method, url, headers, **kwargs)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise _sin_conexion(err) from err

        if status >= 400:
            raise CointraApiError(
                f"Cointra devolvió HTTP {status}: {recortar(payload)}", status=status, retry_after=espera
            )
        return payload

    async def get_instalaciones(self) -> list[dict]:
        result = await self._authed_request("GET", f"{API_BASE}/api/Instalaciones")
        if not isinstance(result, list) or not result:
            raise CointraApiError(f"Respuesta inesperada al listar instalaciones: {recortar(result)}")
        return result

    async def get_id_instalacion(self) -> int:
        """Id de la primera instalación de la cuenta (las demás no se usan)."""
        instalaciones = await self.get_instalaciones()
        try:
            return int(instalaciones[0]["datos"]["IdInstalacion"])
        except (KeyError, IndexError, TypeError, ValueError) as err:
            raise CointraApiError(
                f"La instalación no trae `datos.IdInstalacion`: {recortar(instalaciones[0])}"
            ) from err

    async def get_radiadores(self, id_instalacion: int, id_zona: int = 0) -> list[dict]:
        url = f"{API_BASE}/api/Radiador?IdInstalacion={id_instalacion}&IdZona={id_zona}"
        result = await self._authed_request("GET", url)
        if isinstance(result, dict) and "Message" in result:
            raise CointraApiError(recortar(result["Message"]))
        if not isinstance(result, list) or not all(
            isinstance(r, dict) and "IdRadiador" in r for r in result
        ):
            raise CointraApiError(f"Respuesta inesperada al listar radiadores: {recortar(result)}")
        return result

    async def set_radiador(self, id_radiador: str, cambios: list[dict]) -> dict:
        """Cambia campos de UN radiador concreto.

        idInstalacion debe ir a 0 para que el filtro por 'Heaters' funcione
        y no se aplique el cambio a toda la instalación (comportamiento
        verificado empíricamente contra la API real).
        """
        body = {
            "Zones": [],
            "Heaters": [id_radiador],
            "Cambios": cambios,
            "idCia": self.id_cia or 0,
            "idInstalacion": 0,
        }
        result = await self._authed_request("PUT", f"{API_BASE}/api/Radiador", json=body)
        if isinstance(result, dict) and str(result.get("traza", "")).startswith("---"):
            raise CointraApiError(f"Error del servidor Cointra: {recortar(result.get('traza'))}")
        return result
