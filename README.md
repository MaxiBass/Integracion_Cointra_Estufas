# Radiadores Cointra / Ferroli en local con ESPHome

Control local de radiadores eléctricos WiFi **Cointra** (marca de Ferroli), sin la
nube del fabricante. Un componente de ESPHome sustituye al programa de fábrica del
módulo WiFi (ESP32-S2) y habla directamente con el STM32 que gobierna la resistencia,
la pantalla y el teclado. Home Assistant los ve con su integración ESPHome.

Todo está en [`esphome/`](esphome/LEEME.md): el componente, una configuración de
ejemplo, el protocolo y lo que está comprobado. **Lee el LEEME antes de empezar**:
hay que abrir el radiador, su placa no está aislada de la red eléctrica y conviene
guardar antes una copia del programa original.

Para usarlo desde una configuración propia de ESPHome:

```yaml
external_components:
  - source: github://MaxiBass/Integracion_Cointra_Estufas@main
    components: [cointra_stm]
```

## La integración antigua

Hasta diciembre de 2026 este repositorio tenía también una integración de Home
Assistant («Cointra Electric») que usaba la nube de Ferroli. Se retiró al pasar los
radiadores a control local. Su última versión (0.9.0) sigue en el historial de git,
en el commit `a504768`.
