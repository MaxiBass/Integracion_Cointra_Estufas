#pragma once

#include "cointra_stm.h"
#include "esphome/core/component.h"
#include "esphome/components/climate/climate.h"
#ifdef USE_SENSOR
#include "esphome/components/sensor/sensor.h"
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
  void set_power_limit_sensor(sensor::Sensor *s) { this->power_limit_ = s; }
  void setup() override;

 protected:
  CointraStm *parent_{nullptr};
  sensor::Sensor *error_{nullptr};
  sensor::Sensor *power_limit_{nullptr};
};
#endif

}  // namespace cointra_stm
}  // namespace esphome
