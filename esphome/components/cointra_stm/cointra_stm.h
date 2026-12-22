#pragma once

#include <deque>
#include <functional>
#include <vector>

#include "esphome/core/component.h"
#include "esphome/core/defines.h"
#include "esphome/components/uart/uart.h"
#ifdef USE_TIME
#include "esphome/components/time/real_time_clock.h"
#endif

namespace esphome {
namespace cointra_stm {

// Tipos de mensaje (byte TIPO de la trama).
enum MsgType : uint8_t {
  MSG_WIFI_STATUS_REQ = 0x10,
  MSG_WIFI_STATUS_RESP = 0x11,
  MSG_NETIF_INFO_REQ = 0x12,
  MSG_NETIF_INFO_RESP = 0x13,
  MSG_WIFI_PROV_REQ = 0x14,
  MSG_WIFI_PROV_RESP = 0x15,
  MSG_WIFI_STA_CFG_REQ = 0x16,
  MSG_WIFI_STA_CFG_RESP = 0x17,
  MSG_ESP_INIT_INFO = 0x18,
  MSG_STM_INIT_INFO = 0x19,
  MSG_SET_VAR = 0x1A,
  MSG_SET_INSTRUCTION = 0x1B,
  MSG_SET_TIME = 0x1C,
  MSG_FW_UPDATE_REQ = 0x1D,
  MSG_FW_UPDATE_RESP = 0x1E,
  MSG_SET_CONFIG = 0x1F,
  MSG_WIFI_STA_CFG_ERASE = 0x20,
  MSG_WIFI_PROV_STOP = 0x21,
  MSG_RESET_DEFAULT = 0x22,
  MSG_ENERGY_SET_COUNTER = 0x23,
  MSG_ENERGY_SET_RATE = 0x24,
  MSG_ENERGY_RESET_CNT = 0x25,
  MSG_QRCODE_MSG = 0x26,
  MSG_GET_VAR_REQ = 0x27,
  MSG_SET_COMP = 0x28,
  MSG_NAK = 0xFE,
  MSG_ACK = 0xFF,
};

// Número de cada variable del STM32 (el mismo que usa el firmware original).
enum Var : uint8_t {
  VAR_TS = 0,      // temperatura de la sonda, décimas de °C (int16)
  VAR_HEAT = 1,    // calentando
  VAR_ON = 2,      // encendida / apagada
  VAR_EASY = 3,
  VAR_MODE = 4,    // 1 antihielo, 2 eco, 3 confort, 4 programa
  VAR_TC = 5,      // consigna de confort, décimas de °C
  VAR_DTE = 6,     // diferencia de eco, décimas de °C
  VAR_TA = 7,      // temperatura antihielo, décimas de °C (fija: no admite cambios)
  VAR_MEND = 8,    // fin del modo manual (hora unix)
  VAR_TM = 9,      // temperatura del modo manual, décimas de °C
  VAR_MAN = 10,
  VAR_TSET = 11,   // consigna que aplica el STM32 en este momento
  VAR_ERR = 12,    // código de error
  VAR_P0 = 13,     // programas de los 7 días: 13..19, 12 bytes cada uno
  VAR_PT = 20,
  VAR_WINE = 21,   // detección de ventana abierta, activada
  VAR_WINS = 22,   // ventana abierta detectada
  VAR_ADAPE = 23,  // arranque adaptativo, activado
  VAR_ADAPS = 24,
  VAR_DTS = 25,
  VAR_LOCK = 26,   // bloqueo de teclado
  VAR_TIME = 27,
  VAR_LIGHT = 28,  // brillo de pantalla
  VAR_LIGHTT = 29, // duración del brillo
  VAR_SW = 30,     // versión del STM32 (texto)
  VAR_EH = 31,
  VAR_P = 32,      // potencia nominal, vatios
  VAR_LP = 33,     // límite de potencia, %
};

enum Mode : uint8_t { MODE_ANTIFROST = 1, MODE_ECO = 2, MODE_COMFORT = 3, MODE_PROGRAM = 4 };

// Enlace con el STM32: todavia sin saber (no ha informado), bien o perdido.
enum LinkState : uint8_t { LINK_UNKNOWN, LINK_OK, LINK_LOST };

struct StmState {
  bool valid{false};       // ya ha llegado al menos el informe 1
  bool valid2{false};      // ya ha llegado al menos el informe 2 (ajustes)
  int16_t ts{0};           // décimas de °C
  uint8_t heat{0};
  uint8_t on{0};
  uint8_t easy{0};
  uint8_t mode{0};
  int16_t tc{0};
  int16_t dte{0};
  int16_t ta{0};
  uint32_t mend{0};
  int16_t tm{0};
  uint16_t man{0};
  int16_t tset{0};
  uint16_t err{0};
  uint8_t wine{0}, wins{0}, adape{0}, adaps{0};
  uint16_t dts{0};
  uint16_t lock{0};
  uint32_t time{0};
  uint8_t light{0}, lightt{0};
  uint16_t p{0}, lp{0};
  char sw[15]{0};
};

class CointraStm : public Component, public uart::UARTDevice {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::DATA; }

#ifdef USE_TIME
  void set_time(time::RealTimeClock *t) { this->time_ = t; }
#endif
  void set_refresh_interval(uint32_t ms) { this->refresh_interval_ = ms; }
  void set_log_frames(bool v) { this->log_frames_ = v; }

  const StmState &state() const { return this->state_; }
  // LINK_LOST: varios refrescos seguidos sin informe; lo que se muestra ya no es fiable.
  LinkState link() const { return this->link_; }
  void add_on_state_callback(std::function<void()> &&cb) { this->callbacks_.push_back(std::move(cb)); }

  // Cambia una variable del STM32 (mensaje SET_VAR). size = 1, 2 o 4 bytes.
  void set_var(uint8_t index, uint32_t value, uint8_t size);
  // Cambia una temperatura (VAR_TC o VAR_DTE). En SET_VAR van en medios grados
  // (visto en vivo: 215 dejo la consigna en 107,5 C); en los informes llegan en decimas.
  void set_temperature(Var index, float celsius);
  // Pide al STM32 los dos informes con todas las variables.
  void request_vars();
  // Envía una trama cualquiera (para pruebas desde una lambda).
  void send_raw(uint8_t type, const std::vector<uint8_t> &data) { this->enqueue_(type, data); }

 protected:
  struct Frame {
    uint8_t type;
    std::vector<uint8_t> data;
  };

  // false si no cabe en la cola y se descarta.
  bool enqueue_(uint8_t type, const std::vector<uint8_t> &data);
  void write_frame_(uint8_t type, const uint8_t *data, uint8_t len);
  void process_tx_();
  void handle_byte_(uint8_t b);
  void handle_frame_(uint8_t type, const uint8_t *data, uint8_t len);
  void handle_set_var_(const uint8_t *data, uint8_t len);
  void handle_instruction_(const uint8_t *data, uint8_t len);
  static void apply_var_(StmState &s, uint8_t index, const uint8_t *v, uint8_t len);
  void notify_();
  void refresh_soon_();
  uint32_t now_unix_();

  void send_esp_init_info_();
  void send_wifi_status_();
  void send_netif_info_();
  void send_sta_cfg_();
  void send_time_();

  // Recepción
  enum RxStep : uint8_t { RX_SYNC, RX_LEN, RX_TYPE, RX_DATA, RX_CRC };
  RxStep rx_step_{RX_SYNC};
  uint8_t rx_len_{0}, rx_type_{0}, rx_pos_{0};
  uint8_t rx_buf_[0xF8];
  uint32_t rx_last_byte_{0};

  // Envío: una trama cada vez; se espera su ACK antes de la siguiente.
  std::deque<Frame> tx_queue_;
  bool tx_waiting_{false};
  uint8_t tx_tries_{0};
  uint32_t tx_sent_at_{0};
  uint32_t tx_last_done_{0};

  StmState state_;     // lo que se muestra: lo informado y, encima, las ordenes recien dadas
  StmState reported_;  // solo lo informado por el STM32: a esto se vuelve si una orden no llega
  LinkState link_{LINK_UNKNOWN};
  uint32_t last_report_{0};
  std::vector<std::function<void()>> callbacks_;
#ifdef USE_TIME
  time::RealTimeClock *time_{nullptr};
#endif
  uint32_t refresh_interval_{60000};
  bool log_frames_{false};
  uint32_t last_refresh_{0};
  uint32_t last_wifi_status_{0};
  bool wifi_seen_{false};  // ya ha habido WiFi desde el arranque
  uint32_t last_init_sent_{0};
  uint32_t last_time_sent_{0};
  bool time_sent_{false};
  bool init_done_{false};
};

}  // namespace cointra_stm
}  // namespace esphome
