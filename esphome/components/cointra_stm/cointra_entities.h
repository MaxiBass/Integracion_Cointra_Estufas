#pragma once

#include "cointra_stm.h"
#include "esphome/core/component.h"
#include "esphome/components/climate/climate.h"
#ifdef USE_SENSOR
#include "esphome/components/sensor/sensor.h"
#endif
#ifdef USE_BINARY_SENSOR
#include "esphome/components/binary_sensor/binary_sensor.h"
#endif
#ifdef USE_NUMBER
#include "esphome/components/number/number.h"
#endif
#ifdef USE_SWITCH
#include "esphome/components/switch/switch.h"
#endif

namespace esphome {
namespace cointra_stm {

class CointraClimate : public climate::Climate, public Component {
 public:
  void set_parent(CointraStm *parent) { this->parent_ = parent; }
  void setup() override;
  void dump_config() override;

 protected:
  climate::ClimateTraits traits() override;
  void control(const climate::ClimateCall &call) override;
  void update_();

  CointraStm *parent_{nullptr};
};

#ifdef USE_SENSOR
class CointraSensors : public Component {
 public:
  void set_parent(CointraStm *parent) { this->parent_ = parent; }
  void set_error_sensor(sensor::Sensor *s) { this->error_ = s; }
  void set_nominal_power_sensor(sensor::Sensor *s) { this->nominal_power_ = s; }
  void set_estimated_power_sensor(sensor::Sensor *s) { this->estimated_power_ = s; }
  void setup() override;

 protected:
  CointraStm *parent_{nullptr};
  sensor::Sensor *error_{nullptr};
  sensor::Sensor *nominal_power_{nullptr};
  sensor::Sensor *estimated_power_{nullptr};
};
#endif

#ifdef USE_BINARY_SENSOR
class CointraBinarySensors : public Component {
 public:
  void set_parent(CointraStm *parent) { this->parent_ = parent; }
  void set_heating_sensor(binary_sensor::BinarySensor *s) { this->heating_ = s; }
  void set_open_window_sensor(binary_sensor::BinarySensor *s) { this->open_window_ = s; }
  void set_no_response_sensor(binary_sensor::BinarySensor *s) { this->no_response_ = s; }
  void setup() override;

 protected:
  CointraStm *parent_{nullptr};
  binary_sensor::BinarySensor *heating_{nullptr};
  binary_sensor::BinarySensor *open_window_{nullptr};
  binary_sensor::BinarySensor *no_response_{nullptr};
};
#endif

#ifdef USE_NUMBER
// Ajuste numérico: brillo, duración del brillo, límite de potencia y temperaturas.
class CointraNumber : public number::Number, public Component {
 public:
  void set_parent(CointraStm *parent) { this->parent_ = parent; }
  void set_var_index(Var index) { this->index_ = index; }
  void setup() override;

 protected:
  void control(float value) override;

  CointraStm *parent_{nullptr};
  Var index_{VAR_LIGHT};
};
#endif

#ifdef USE_SWITCH
// Ajuste de sí o no: bloqueo del teclado y detección de ventana abierta.
class CointraSwitch : public switch_::Switch, public Component {
 public:
  void set_parent(CointraStm *parent) { this->parent_ = parent; }
  void set_var_index(Var index) { this->index_ = index; }
  void setup() override;

 protected:
  void write_state(bool state) override;

  CointraStm *parent_{nullptr};
  Var index_{VAR_LOCK};
};
#endif

}  // namespace cointra_stm
}  // namespace esphome
