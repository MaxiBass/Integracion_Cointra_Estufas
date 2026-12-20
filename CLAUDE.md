# Integracion_Cointra_Estufas

Componente de ESPHome para controlar en local los radiadores WiFi
Cointra/Ferroli de Maxi. La integración de la nube que había aquí se retiró el
20/12/2026 (última versión en el commit `a504768`); el nombre del repo se quedó.

Es **público**, y tiene que seguir siéndolo: el ESPHome de Home Assistant descarga
de aquí el componente (`github://MaxiBass/Integracion_Cointra_Estufas@main`). Por eso:

- **No mover ni borrar `esphome/components/`**, ni cambiar el nombre del repo o su
  visibilidad: los radiadores dejarían de poder compilarse y actualizarse.
- **Nunca** subir datos reales de casa: claves, IPs, MAC, ni los nombres de los
  radiadores (son las habitaciones). Tampoco los volcados del programa original,
  que llevan dentro la clave del WiFi.

## Estructura

```
esphome/
  LEEME.md                 protocolo, qué está comprobado y qué no, instalación
  components/cointra_stm/  el componente
  estufa-ejemplo.yaml      configuración de ejemplo
  secrets.yaml.ejemplo     plantilla; secrets.yaml está en .gitignore
```

## Entorno

- Las configuraciones reales están en el ESPHome de Home Assistant
  (`/Volumes/config/esphome/`; si no está montado:
  `osascript -e 'mount volume "smb://IP_DE_HOME_ASSISTANT/config"'`).
- Los datos del WiFi ya están en el `secrets.yaml` de ese ESPHome (claves
  `wifi_ssid` y `wifi_password`): **no se le piden a Maxi**. `esphome/secrets.yaml`
  de este repo es una copia local con esas dos claves más las de API y OTA. Nunca se
  muestra su contenido ni se sube.

## Flujo para editar

1. Editar en `esphome/components/cointra_stm/`.
2. Compilar `estufa-ejemplo.yaml` con ESPHome (usa el componente local).
3. Probar en un radiador por red (`esphome upload … --device IP`). Con los 230 V
   puestos no se toca la placa ni se conecta el USB.
4. Actualizar `LEEME.md` si cambia algo comprobado.
5. Commit y push a `main`, revisando antes el diff. Lo que llega a `main` es lo que
   usa el ESPHome de Home Assistant en la siguiente compilación.
