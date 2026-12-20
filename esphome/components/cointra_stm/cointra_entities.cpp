#include "cointra_entities.h"

#include <cmath>
#include <cstring>

#include "esphome/core/log.h"

namespace esphome {
namespace cointra_stm {

static const char *const TAG = "cointra_stm.climate";
static const char *const PRESET_ANTIFROST = "Antihielo";
static const char *const PRESET_PROGRAM = "Programa";

void CointraClimate::setup() {
  this->set_supported_custom_presets({PRESET_ANTIFROST, PRESET_PROGRAM});
  this->parent_->add_on_state_callback([this]() { this->update_(); });
}

void CointraClimate::dump_config() { LOG_CLIMATE("", "Cointra", this); }

climate::ClimateTraits CointraClimate::traits() {
  auto traits = climate::ClimateTraits();
  traits.add_feature_flags(climate::CLIMATE_SUPPORTS_CURRENT_TEMPERATURE | climate::CLIMATE_SUPPORTS_ACTION);
  traits.set_supported_modes({climate::CLIMATE_MODE_OFF, climate::CLIMATE_MODE_HEAT});
  traits.set_supported_presets({climate::CLIMATE_PRESET_COMFORT, climate::CLIMATE_PRESET_ECO});
  traits.set_visual_min_temperature(7.0f);
  traits.set_visual_max_temperature(30.0f);
  traits.set_visual_target_temperature_step(0.5f);
  traits.set_visual_current_temperature_step(0.1f);
  return traits;
}

void CointraClimate::control(const climate::ClimateCall &call) {
  const StmState &s = this->parent_->state();

  if (call.get_mode().has_value()) {
    const bool on = *call.get_mode() != climate::CLIMATE_MODE_OFF;
    this->parent_->set_var(VAR_ON, on ? 1 : 0, 1);
  }

  if (call.get_preset().has_value()) {
    switch (*call.get_preset()) {
      case climate::CLIMATE_PRESET_COMFORT:
        this->parent_->set_var(VAR_MODE, MODE_COMFORT, 1);
        break;
      case climate::CLIMATE_PRESET_ECO:
        this->parent_->set_var(VAR_MODE, MODE_ECO, 1);
        break;
      default:
        break;
    }
  } else if (call.has_custom_preset()) {
    if (call.get_custom_preset() == PRESET_ANTIFROST) {
      this->parent_->set_var(VAR_MODE, MODE_ANTIFROST, 1);
    } else if (call.get_custom_preset() == PRESET_PROGRAM) {
      this->parent_->set_var(VAR_MODE, MODE_PROGRAM, 1);
    }
  }

  if (call.get_target_temperature().has_value()) {
    const float t = *call.get_target_temperature();
    const int16_t tenths = (int16_t) lroundf(t * 10.0f);
    // La consigna de confort es la unica que se cambia desde aqui.
    if (this->parent_->state().mode == MODE_COMFORT || !s.valid) {
      this->parent_->set_var(VAR_TC, (uint16_t) tenths, 2);
    } else {
      ESP_LOGW(TAG, "La consigna solo se cambia en modo confort (modo actual %u)", this->parent_->state().mode);
    }
  }
  // set_var ya avisa a update_() con el estado nuevo.
}

void CointraClimate::update_() {
  const StmState &s = this->parent_->state();
  if (!s.valid)
    return;

  this->mode = s.on ? climate::CLIMATE_MODE_HEAT : climate::CLIMATE_MODE_OFF;
  if (!s.on) {
    this->action = climate::CLIMATE_ACTION_OFF;
  } else {
    this->action = s.heat ? climate::CLIMATE_ACTION_HEATING : climate::CLIMATE_ACTION_IDLE;
  }
  this->current_temperature = s.ts / 10.0f;

  float target = NAN;
  switch (s.mode) {
    case MODE_COMFORT:
      this->set_preset_(climate::CLIMATE_PRESET_COMFORT);
      target = s.tc / 10.0f;
      break;
    case MODE_ECO:
      this->set_preset_(climate::CLIMATE_PRESET_ECO);
      // Sin confirmar: eco = confort menos la diferencia de eco.
      target = s.tset > 0 ? s.tset / 10.0f : (s.tc - s.dte) / 10.0f;
      break;
    case MODE_ANTIFROST:
      this->set_custom_preset_(PRESET_ANTIFROST);
      target = s.ta / 10.0f;
      break;
    case MODE_PROGRAM:
      this->set_custom_preset_(PRESET_PROGRAM);
      target = s.tset > 0 ? s.tset / 10.0f : s.tc / 10.0f;
      break;
    default:
      target = s.tc / 10.0f;
      break;
  }
  this->target_temperature = target;
  this->publish_state();
}

#ifdef USE_SENSOR
void CointraSensors::setup() {
  this->parent_->add_on_state_callback([this]() {
    const StmState &s = this->parent_->state();
    if (!s.valid)
      return;
    if (this->error_ != nullptr && (!this->error_->has_state() || this->error_->state != s.err))
      this->error_->publish_state(s.err);
    if (this->power_limit_ != nullptr && (!this->power_limit_->has_state() || this->power_limit_->state != s.p))
      this->power_limit_->publish_state(s.p);
  });
}
#endif

}  // namespace cointra_stm
}  // namespace esphome
