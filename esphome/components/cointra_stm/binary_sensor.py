import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import binary_sensor
from esphome.const import CONF_ID, DEVICE_CLASS_HEAT, DEVICE_CLASS_WINDOW

from . import CONF_COINTRA_STM_ID, CointraStm, cointra_ns

DEPENDENCIES = ["cointra_stm"]

CONF_HEATING = "heating"
CONF_OPEN_WINDOW = "open_window"

CointraBinarySensors = cointra_ns.class_("CointraBinarySensors", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(CointraBinarySensors),
        cv.GenerateID(CONF_COINTRA_STM_ID): cv.use_id(CointraStm),
        cv.Optional(CONF_HEATING): binary_sensor.binary_sensor_schema(
            device_class=DEVICE_CLASS_HEAT,
        ),
        # Lo deduce el radiador por la caída de temperatura; solo si la detección
        # de ventana abierta está activada.
        cv.Optional(CONF_OPEN_WINDOW): binary_sensor.binary_sensor_schema(
            device_class=DEVICE_CLASS_WINDOW,
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_parent(await cg.get_variable(config[CONF_COINTRA_STM_ID])))
    if CONF_HEATING in config:
        cg.add(var.set_heating_sensor(await binary_sensor.new_binary_sensor(config[CONF_HEATING])))
    if CONF_OPEN_WINDOW in config:
        cg.add(var.set_open_window_sensor(await binary_sensor.new_binary_sensor(config[CONF_OPEN_WINDOW])))
