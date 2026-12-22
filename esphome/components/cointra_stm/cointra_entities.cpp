#include "cointra_entities.h"

#include <cmath>
#include <cstring>

#include "esphome/core/log.h"

namespace esphome {
namespace cointra_stm {

static const char *const TAG = "cointra_stm.climate";
static const char *const PRESET_ANTIFROST = "Antihielo";

void CointraClimate::setup() {
  this->set_supported_custom_presets({PRESET_ANTIFROST});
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
    // El modo programa no se ofrece: los horarios no se pueden editar desde aqui y sin
    // ellos el radiador se queda en 7 C. Si lo dejaron puesto en el teclado, al encender
    // desde aqui se pasa a confort.
    if (on && s.mode == MODE_PROGRAM && !call.get_preset().has_value() && !call.has_custom_preset())
      this->parent_->set_var(VAR_MODE, MODE_COMFORT, 1);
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
    }
  }

  if (call.get_target_temperature().has_value()) {
    const float t = *call.get_target_temperature();
    // La consigna de confort es la unica que se cambia desde aqui.
    if (s.mode == MODE_COMFORT || !s.valid) {
      this->parent_->set_temperature(VAR_TC, t);
    } else {
      ESP_LOGW(TAG, "La consigna solo se cambia en modo confort (modo actual %u)", s.mode);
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
  // Sin respuesta del STM32 no se sabe la temperatura: mejor ninguna que una vieja. El modo
  // no se puede dejar en blanco: se queda en lo ultimo que informo.
  this->current_temperature = this->parent_->link() == LINK_LOST ? NAN : s.ts / 10.0f;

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
      // Solo se puede poner en el teclado; aqui se muestra sin ningun modo.
      this->preset.reset();
      this->clear_custom_preset_();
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
static void publish_if_changed(sensor::Sensor *s, float v) {
  if (s == nullptr)
    return;
  if (s->has_state() && (s->state == v || (std::isnan(s->state) && std::isnan(v))))
    return;
  s->publish_state(v);
}

void CointraSensors::setup() {
  this->parent_->add_on_state_callback([this]() {
    const StmState &s = this->parent_->state();
    const bool lost = this->parent_->link() == LINK_LOST;  // sin respuesta: desconocido
    if (s.valid)
      publish_if_changed(this->error_, lost ? NAN : s.err);
    if (s.valid2)
      publish_if_changed(this->nominal_power_, s.p);
    // Estimacion, no medida: potencia nominal por el limite, solo mientras calienta.
    if (s.valid && s.valid2)
      publish_if_changed(this->estimated_power_, lost ? NAN : s.on && s.heat ? s.p * s.lp / 100.0f : 0.0f);
  });
}
#endif

#ifdef USE_BINARY_SENSOR
static void publish_or_invalidate(binary_sensor::BinarySensor *b, bool known, bool v) {
  if (b == nullptr)
    return;
  if (known) {
    b->publish_state(v);
  } else if (b->has_state()) {
    b->invalidate_state();
  }
}

void CointraBinarySensors::setup() {
  this->parent_->add_on_state_callback([this]() {
    const StmState &s = this->parent_->state();
    const LinkState link = this->parent_->link();
    if (link != LINK_UNKNOWN && this->no_response_ != nullptr)
      this->no_response_->publish_state(link == LINK_LOST);
    if (s.valid)
      publish_or_invalidate(this->heating_, link != LINK_LOST, s.on && s.heat);
    if (s.valid2)
      publish_or_invalidate(this->open_window_, link != LINK_LOST, s.wins != 0);
  });
}
#endif

#ifdef USE_NUMBER
void CointraNumber::setup() {
  this->parent_->add_on_state_callback([this]() {
    const StmState &s = this->parent_->state();
    // La bajada en eco llega en el informe 1; el resto, en el 2.
    if (this->index_ == VAR_DTE ? !s.valid : !s.valid2)
      return;
    float v;
    switch (this->index_) {
      case VAR_DTE: v = s.dte / 10.0f; break;
      case VAR_LIGHT: v = s.light; break;
      case VAR_LIGHTT: v = s.lightt; break;
      case VAR_LP: v = s.lp; break;
      default: return;
    }
    if (!this->has_state() || this->state != v)
      this->publish_state(v);
  });
}

void CointraNumber::control(float value) {
  // number ya ha comprobado los limites. El valor pedido se refleja al momento.
  if (this->index_ == VAR_DTE) {
    this->parent_->set_temperature(this->index_, value);
  } else {
    this->parent_->set_var(this->index_, (uint32_t) lroundf(value), 1);
  }
}
#endif

#ifdef USE_SWITCH
void CointraSwitch::setup() {
  this->parent_->add_on_state_callback([this]() {
    const StmState &s = this->parent_->state();
    if (s.valid2)
      this->publish_state((this->index_ == VAR_WINE ? s.wine : s.lock) != 0);
  });
}

void CointraSwitch::write_state(bool state) { this->parent_->set_var(this->index_, state ? 1 : 0, 1); }
#endif

}  // namespace cointra_stm
}  // namespace esphome
