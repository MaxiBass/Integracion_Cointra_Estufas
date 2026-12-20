import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import sensor
from esphome.const import CONF_ID, ENTITY_CATEGORY_DIAGNOSTIC

from . import CONF_COINTRA_STM_ID, CointraStm, cointra_ns

DEPENDENCIES = ["cointra_stm"]

CONF_ERROR_CODE = "error_code"
CONF_POWER_LIMIT = "power_limit"

CointraSensors = cointra_ns.class_("CointraSensors", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(CointraSensors),
        cv.GenerateID(CONF_COINTRA_STM_ID): cv.use_id(CointraStm),
        cv.Optional(CONF_ERROR_CODE): sensor.sensor_schema(
            accuracy_decimals=0,
            entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
            icon="mdi:alert-circle-outline",
        ),
        cv.Optional(CONF_POWER_LIMIT): sensor.sensor_schema(
            accuracy_decimals=0,
            unit_of_measurement="W",
            entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_parent(await cg.get_variable(config[CONF_COINTRA_STM_ID])))
    if CONF_ERROR_CODE in config:
        cg.add(var.set_error_sensor(await sensor.new_sensor(config[CONF_ERROR_CODE])))
    if CONF_POWER_LIMIT in config:
        cg.add(var.set_power_limit_sensor(await sensor.new_sensor(config[CONF_POWER_LIMIT])))
