import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import climate

from . import CONF_COINTRA_STM_ID, CointraStm, cointra_ns

DEPENDENCIES = ["cointra_stm"]

CointraClimate = cointra_ns.class_("CointraClimate", climate.Climate, cg.Component)

CONFIG_SCHEMA = (
    climate.climate_schema(CointraClimate)
    .extend({cv.GenerateID(CONF_COINTRA_STM_ID): cv.use_id(CointraStm)})
    .extend(cv.COMPONENT_SCHEMA)
)


async def to_code(config):
    var = await climate.new_climate(config)
    await cg.register_component(var, config)
    cg.add(var.set_parent(await cg.get_variable(config[CONF_COINTRA_STM_ID])))
