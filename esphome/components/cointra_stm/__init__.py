"""Enlace serie entre el ESP32-S2 y el STM32 de los radiadores Cointra/Ferroli.

Protocolo sacado del firmware original (proyecto esp_base, versión 27):
trama 0x55, LEN, TIPO, DATOS[LEN], CRC-8 (polinomio reflejado 0x8C, inicio 0xA5).
"""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import time as time_, uart
from esphome.const import CONF_ID, CONF_TIME_ID

CODEOWNERS = []
DEPENDENCIES = ["uart"]
AUTO_LOAD = []
MULTI_CONF = False

CONF_COINTRA_STM_ID = "cointra_stm_id"
CONF_REFRESH_INTERVAL = "refresh_interval"
CONF_LOG_FRAMES = "log_frames"

cointra_ns = cg.esphome_ns.namespace("cointra_stm")
CointraStm = cointra_ns.class_("CointraStm", cg.Component, uart.UARTDevice)

CONFIG_SCHEMA = (
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(CointraStm),
            cv.Optional(CONF_TIME_ID): cv.use_id(time_.RealTimeClock),
            # Cada cuánto se piden al STM32 los dos informes con todas las variables.
            cv.Optional(
                CONF_REFRESH_INTERVAL, default="60s"
            ): cv.positive_time_period_milliseconds,
            # Vuelca en el log (nivel DEBUG) cada trama enviada y recibida.
            cv.Optional(CONF_LOG_FRAMES, default=False): cv.boolean,
        }
    )
    .extend(cv.COMPONENT_SCHEMA)
    .extend(uart.UART_DEVICE_SCHEMA)
)

FINAL_VALIDATE_SCHEMA = uart.final_validate_device_schema(
    "cointra_stm", baud_rate=115200, require_tx=True, require_rx=True
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await uart.register_uart_device(var, config)
    if CONF_TIME_ID in config:
        cg.add(var.set_time(await cg.get_variable(config[CONF_TIME_ID])))
    cg.add(var.set_refresh_interval(config[CONF_REFRESH_INTERVAL]))
    cg.add(var.set_log_frames(config[CONF_LOG_FRAMES]))
