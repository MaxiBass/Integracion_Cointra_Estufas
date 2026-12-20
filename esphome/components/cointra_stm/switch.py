import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import switch
from esphome.const import ENTITY_CATEGORY_CONFIG

from . import CONF_COINTRA_STM_ID, CointraStm, cointra_ns

DEPENDENCIES = ["cointra_stm"]

CONF_KEYPAD_LOCK = "keypad_lock"
CONF_WINDOW_DETECTION = "window_detection"

CointraSwitch = cointra_ns.class_("CointraSwitch", switch.Switch, cg.Component)
Var = cointra_ns.enum("Var")

# clave -> variable del STM32
SWITCHES = {
    CONF_KEYPAD_LOCK: Var.VAR_LOCK,
    CONF_WINDOW_DETECTION: Var.VAR_WINE,
}

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_COINTRA_STM_ID): cv.use_id(CointraStm),
        # Sin restaurar nada al arrancar: manda lo que tenga guardado el STM32.
        cv.Optional(CONF_KEYPAD_LOCK): switch.switch_schema(
            CointraSwitch,
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon="mdi:lock",
            default_restore_mode="DISABLED",
        ).extend(cv.COMPONENT_SCHEMA),
        cv.Optional(CONF_WINDOW_DETECTION): switch.switch_schema(
            CointraSwitch,
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon="mdi:window-open-variant",
            default_restore_mode="DISABLED",
        ).extend(cv.COMPONENT_SCHEMA),
    }
)


async def to_code(config):
    parent = await cg.get_variable(config[CONF_COINTRA_STM_ID])
    for key, index in SWITCHES.items():
        if key not in config:
            continue
        var = await switch.new_switch(config[key])
        await cg.register_component(var, config[key])
        cg.add(var.set_parent(parent))
        cg.add(var.set_var_index(index))
