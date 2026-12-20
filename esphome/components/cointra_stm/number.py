import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import number
from esphome.const import (
    ENTITY_CATEGORY_CONFIG,
    UNIT_PERCENT,
    UNIT_SECOND,
)

from . import CONF_COINTRA_STM_ID, CointraStm, cointra_ns

DEPENDENCIES = ["cointra_stm"]

CONF_BRIGHTNESS = "brightness"
CONF_BRIGHTNESS_DURATION = "brightness_duration"

CointraNumber = cointra_ns.class_("CointraNumber", number.Number, cg.Component)
Var = cointra_ns.enum("Var")

# clave -> (variable del STM32, mínimo, máximo). Mismos límites que la app oficial.
NUMBERS = {
    CONF_BRIGHTNESS: (Var.VAR_LIGHT, 0, 100),
    CONF_BRIGHTNESS_DURATION: (Var.VAR_LIGHTT, 1, 240),
}

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_COINTRA_STM_ID): cv.use_id(CointraStm),
        cv.Optional(CONF_BRIGHTNESS): number.number_schema(
            CointraNumber,
            unit_of_measurement=UNIT_PERCENT,
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon="mdi:brightness-6",
        ).extend(cv.COMPONENT_SCHEMA),
        cv.Optional(CONF_BRIGHTNESS_DURATION): number.number_schema(
            CointraNumber,
            unit_of_measurement=UNIT_SECOND,
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon="mdi:timer-outline",
        ).extend(cv.COMPONENT_SCHEMA),
    }
)


async def to_code(config):
    parent = await cg.get_variable(config[CONF_COINTRA_STM_ID])
    for key, (index, min_value, max_value) in NUMBERS.items():
        if key not in config:
            continue
        var = await number.new_number(
            config[key], min_value=min_value, max_value=max_value, step=1
        )
        await cg.register_component(var, config[key])
        cg.add(var.set_parent(parent))
        cg.add(var.set_var_index(index))
