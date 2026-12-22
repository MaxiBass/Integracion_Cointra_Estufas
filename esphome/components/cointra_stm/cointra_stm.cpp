#include "cointra_stm.h"

#include <cmath>
#include <cstring>
#include <ctime>

#include "esphome/core/application.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"
#include "esphome/components/network/util.h"

namespace esphome {
namespace cointra_stm {

static const char *const TAG = "cointra_stm";

static const uint8_t SYNC = 0x55;
static const uint8_t MAX_DATA = 0xF4;
static const uint32_t ACK_TIMEOUT_MS = 500;
static const uint32_t TX_GAP_MS = 60;
static const uint8_t MAX_TRIES = 3;
static const uint32_t RX_BYTE_TIMEOUT_MS = 200;
static const uint32_t WIFI_STATUS_INTERVAL_MS = 30000;
// Refrescos seguidos sin informe para dar el enlace por perdido, y margen para los reintentos.
static const uint8_t LINK_LOST_REFRESHES = 3;
static const uint32_t LINK_LOST_MARGIN_MS = 10000;

// Carga fija de MSG_GET_VAR_REQ, tal cual la manda el firmware original.
static const uint8_t GET_VAR_REQ[16] = {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                                        0xFF, 0x01, 0x02, 0x03, 0x02, 0x02, 0x03, 0x03};

// CRC-8 reflejado, polinomio 0x8C (Dallas/Maxim), valor inicial 0xA5.
static uint8_t crc_update(uint8_t crc, uint8_t b) {
  for (uint8_t i = 0; i < 8; i++) {
    uint8_t mix = (crc ^ b) & 0x01;
    crc >>= 1;
    if (mix)
      crc ^= 0x8C;
    b >>= 1;
  }
  return crc;
}

// Bytes en hexadecimal para el log (bufer fijo: solo se usa desde el bucle principal).
static const char *hex(const uint8_t *data, size_t len) {
  static char buf[format_hex_pretty_size(0xF8) + 1];
  if (len == 0 || data == nullptr) {
    buf[0] = 0;
    return buf;
  }
  format_hex_pretty_to(buf, sizeof(buf), data, len, ' ');
  return buf;
}

static inline uint16_t rd16(const uint8_t *p) { return (uint16_t) p[0] | ((uint16_t) p[1] << 8); }
static inline uint32_t rd32(const uint8_t *p) {
  return (uint32_t) p[0] | ((uint32_t) p[1] << 8) | ((uint32_t) p[2] << 16) | ((uint32_t) p[3] << 24);
}
static inline void wr32(std::vector<uint8_t> &v, size_t pos, uint32_t x) {
  v[pos] = x & 0xFF;
  v[pos + 1] = (x >> 8) & 0xFF;
  v[pos + 2] = (x >> 16) & 0xFF;
  v[pos + 3] = (x >> 24) & 0xFF;
}

void CointraStm::setup() {
  // Igual que el firmware original: primero se presenta el ESP; el STM32 contesta
  // con MSG_STM_INIT_INFO y entonces se le piden las variables.
  this->last_report_ = millis();  // el plazo para informar cuenta desde el arranque
  this->send_esp_init_info_();
}

void CointraStm::dump_config() {
  ESP_LOGCONFIG(TAG, "Cointra STM32:");
  ESP_LOGCONFIG(TAG, "  Refresco de variables: %u ms", (unsigned) this->refresh_interval_);
  ESP_LOGCONFIG(TAG, "  Version STM32: %s", this->state_.sw[0] ? this->state_.sw : "(sin recibir)");
}

uint32_t CointraStm::now_unix_() {
#ifdef USE_TIME
  if (this->time_ != nullptr) {
    auto t = this->time_->now();
    if (t.is_valid())
      return (uint32_t) t.timestamp;
  }
#endif
  return 0;
}

void CointraStm::loop() {
  while (this->available()) {
    uint8_t b;
    if (!this->read_byte(&b))
      break;
    this->rx_last_byte_ = millis();
    this->handle_byte_(b);
  }
  // La hora se toma despues de leer: las tramas recibidas ponen a cero varias de estas
  // cuentas. Y una trama solo se da por cortada con el bufer ya vacio: si el bucle se
  // retrasa a mitad de una, el resto puede estar esperando ahi.
  const uint32_t now = millis();
  if (this->rx_step_ != RX_SYNC && now - this->rx_last_byte_ > RX_BYTE_TIMEOUT_MS) {
    ESP_LOGW(TAG, "Trama a medias descartada");
    this->rx_step_ = RX_SYNC;
  }

  // Estado del WiFi: el original lo manda cada 30 s (el STM32 pinta el icono con él).
  if (this->init_done_ && (now - this->last_wifi_status_ > WIFI_STATUS_INTERVAL_MS ||
                            (!this->wifi_seen_ && network::is_connected()))) {
    this->last_wifi_status_ = now;
    this->send_wifi_status_();
  }
  // Hora: en cuanto la haya, y después una vez por hora.
  // (now_unix_ calcula la hora local: se deja para el final para no hacerlo en cada vuelta).
  if (this->init_done_ && (!this->time_sent_ || now - this->last_time_sent_ > 3600000UL) &&
      this->now_unix_() != 0) {
    this->send_time_();
  }
  // Refresco periódico de todas las variables.
  if (this->init_done_ && this->refresh_interval_ != 0 && now - this->last_refresh_ > this->refresh_interval_) {
    this->request_vars();
  }
  // Varios refrescos sin informe: lo que se muestra ya no es fiable y hay que decirlo. Cuenta
  // el informe y no cualquier trama: un STM32 que confirma pero no informa tampoco sirve.
  if (this->refresh_interval_ != 0 && this->link_ != LINK_LOST &&
      now - this->last_report_ > LINK_LOST_REFRESHES * this->refresh_interval_ + LINK_LOST_MARGIN_MS) {
    this->link_ = LINK_LOST;
    ESP_LOGE(TAG, "El STM32 no contesta: %u s sin informes", (unsigned) ((now - this->last_report_) / 1000));
    this->notify_();
  }
  // Si el STM32 no se ha presentado, se insiste cada 5 s.
  if (!this->init_done_ && now - this->last_init_sent_ > 5000) {
    this->send_esp_init_info_();
  }

  this->process_tx_();
}

// ---------------------------------------------------------------- envío

bool CointraStm::enqueue_(uint8_t type, const std::vector<uint8_t> &data) {
  if (data.size() > MAX_DATA) {
    ESP_LOGE(TAG, "Trama 0x%02X demasiado larga (%u)", type, (unsigned) data.size());
    return false;
  }
  if (this->tx_queue_.size() >= 24) {
    ESP_LOGW(TAG, "Cola de envio llena; se descarta 0x%02X", type);
    return false;
  }
  this->tx_queue_.push_back(Frame{type, data});
  return true;
}

void CointraStm::write_frame_(uint8_t type, const uint8_t *data, uint8_t len) {
  uint8_t buf[3 + MAX_DATA + 1];
  buf[0] = SYNC;
  buf[1] = len;
  buf[2] = type;
  if (len)
    memcpy(buf + 3, data, len);
  uint8_t crc = 0xA5;
  for (size_t i = 0; i < (size_t) 3 + len; i++)
    crc = crc_update(crc, buf[i]);
  buf[3 + len] = crc;
  this->write_array(buf, 4 + len);
  if (this->log_frames_ && type != MSG_ACK) {
    ESP_LOGD(TAG, "TX 0x%02X (%u): %s", type, len, hex(data, len));
  }
}

void CointraStm::process_tx_() {
  const uint32_t now = millis();
  if (this->tx_waiting_) {
    if (now - this->tx_sent_at_ < ACK_TIMEOUT_MS)
      return;
    if (this->tx_tries_ >= MAX_TRIES) {
      const bool order = this->tx_queue_.front().type == MSG_SET_VAR;
      ESP_LOGW(TAG, "Sin ACK del STM32 para 0x%02X tras %u intentos", this->tx_queue_.front().type, MAX_TRIES);
      this->tx_queue_.pop_front();
      this->tx_waiting_ = false;
      this->tx_tries_ = 0;  // la trama siguiente empieza con todos sus intentos
      this->tx_last_done_ = now;
      if (order) {
        // set_var ya habia mostrado el valor pedido, pero la orden no ha llegado.
        ESP_LOGW(TAG, "Orden perdida: se vuelve a mostrar lo ultimo que informo el STM32");
        this->state_ = this->reported_;
        this->notify_();
      }
      return;
    }
    this->tx_waiting_ = false;  // reintento
  }
  if (this->tx_queue_.empty() || now - this->tx_last_done_ < TX_GAP_MS)
    return;
  // No se empieza a enviar con una trama entrante a medias.
  if (this->rx_step_ != RX_SYNC)
    return;
  const Frame &f = this->tx_queue_.front();
  this->write_frame_(f.type, f.data.data(), (uint8_t) f.data.size());
  this->tx_waiting_ = true;
  this->tx_tries_++;
  this->tx_sent_at_ = now;
}

void CointraStm::set_var(uint8_t index, uint32_t value, uint8_t size) {
  if (size != 1 && size != 2 && size != 4) {
    ESP_LOGE(TAG, "set_var: tamano %u no valido", size);
    return;
  }
  // DATOS = hora unix (4) + numero de variable (4) + valor.
  std::vector<uint8_t> d(8 + size, 0);
  wr32(d, 0, this->now_unix_());
  wr32(d, 4, index);
  for (uint8_t i = 0; i < size; i++)
    d[8 + i] = (value >> (8 * i)) & 0xFF;
  ESP_LOGI(TAG, "SET_VAR %u = %u", index, (unsigned) value);
  if (!this->enqueue_(MSG_SET_VAR, d))
    return;
  // El STM32 no repite el informe tras un SET_VAR: se refleja ya el valor pedido. Si al
  // final no lo confirma, process_tx_ lo deshace.
  apply_var_(this->state_, index, d.data() + 8, size);
  this->notify_();
  this->refresh_soon_();
}

void CointraStm::set_temperature(Var index, float celsius) {
  // Limites de seguridad: una consigna nunca sale de aqui con un valor absurdo.
  float lo, hi;
  int16_t *field;
  switch (index) {
    case VAR_TC: lo = 7.0f; hi = 30.0f; field = &this->state_.tc; break;
    case VAR_DTE: lo = 0.5f; hi = 6.0f; field = &this->state_.dte; break;
    default:
      ESP_LOGE(TAG, "La variable %u no es una temperatura que se pueda cambiar", index);
      return;
  }
  if (std::isnan(celsius) || celsius < lo || celsius > hi) {
    ESP_LOGW(TAG, "Temperatura fuera de rango para la variable %u: %.1f", index, celsius);
    return;
  }
  const uint16_t half = (uint16_t) lroundf(celsius * 2.0f);
  std::vector<uint8_t> d(10, 0);
  wr32(d, 0, this->now_unix_());
  wr32(d, 4, index);
  d[8] = half & 0xFF;
  d[9] = half >> 8;
  ESP_LOGI(TAG, "Temperatura %.1f C (SET_VAR %u = %u)", celsius, index, half);
  if (!this->enqueue_(MSG_SET_VAR, d))
    return;
  *field = (int16_t) (half * 5);
  this->notify_();
  this->refresh_soon_();
}

void CointraStm::refresh_soon_() {
  // Tras una orden se piden las variables sin esperar al refresco periodico: una vez
  // enseguida y otra algo despues, por si la resistencia tarda en conectar. Con varias
  // ordenes seguidas, cada una vuelve a empezar la cuenta.
  this->set_timeout("refresco_1", 1500, [this]() { this->request_vars(); });
  this->set_timeout("refresco_2", 8000, [this]() { this->request_vars(); });
}

void CointraStm::request_vars() {
  this->last_refresh_ = millis();
  this->enqueue_(MSG_GET_VAR_REQ, std::vector<uint8_t>(GET_VAR_REQ, GET_VAR_REQ + sizeof(GET_VAR_REQ)));
}

void CointraStm::send_esp_init_info_() {
  this->last_init_sent_ = millis();
  // 28 bytes: 8 (identificador, sin descifrar: ceros) + MAC (6) + version (10) + hora (4).
  std::vector<uint8_t> d(28, 0);
  uint8_t mac[6];
  get_mac_address_raw(mac);
  memcpy(&d[8], mac, 6);
  static const char VERSION[10] = "V0.00.27";
  memcpy(&d[14], VERSION, sizeof(VERSION));
  wr32(d, 24, this->now_unix_());
  this->enqueue_(MSG_ESP_INIT_INFO, d);
}

void CointraStm::send_wifi_status_() {
  // 8 bytes: [0] estado de la estacion (0 sin red, 1 sin IP, 2 conectada, 3 desconectada),
  // [1] modo WiFi (1 = estacion), [2] enlace con el servidor, [4..7] hora unix o 0.
  // Nunca se le cuenta al STM32 que no hay WiFi: al recibir "desconectada" invierte los
  // colores de la pantalla y se queda asi hasta que alguien toca un boton (visto en vivo).
  // Pasaba en cada arranque y en cada microcorte. Antes de la primera conexion no se manda
  // nada; despues, siempre "conectada". Si se cae el WiFi se ve en Home Assistant.
  if (!this->wifi_seen_) {
    if (!network::is_connected())
      return;
    this->wifi_seen_ = true;
  }
  std::vector<uint8_t> d(8, 0);
  d[0] = 2;
  d[1] = 1;
  d[2] = 1;
  wr32(d, 4, this->now_unix_());
  this->enqueue_(MSG_WIFI_STATUS_RESP, d);
}

void CointraStm::send_netif_info_() {
  // 21 bytes en el original (estructura sin descifrar). Se mandan ceros: la clave
  // y los datos de la red no salen del ESP.
  this->enqueue_(MSG_NETIF_INFO_RESP, std::vector<uint8_t>(21, 0));
}

void CointraStm::send_sta_cfg_() {
  // 184 bytes en el original (SSID y contrasena). Se manda vacio a proposito.
  this->enqueue_(MSG_WIFI_STA_CFG_RESP, std::vector<uint8_t>(184, 0));
}

void CointraStm::send_time_() {
  const uint32_t ts = this->now_unix_();
  if (ts == 0)
    return;
  // 8 bytes: hora unix UTC (4), [4] horario de verano (suma 1 h), [5] huso en CUARTOS de
  // hora (el original lo multiplica por 900 s: +1 h = 4), resto 0.
  std::vector<uint8_t> d(8, 0);
  wr32(d, 0, ts);
  time_t t = (time_t) ts;
  struct tm lt;
  localtime_r(&t, &lt);
  struct tm gt;
  gmtime_r(&t, &gt);
  int days = lt.tm_yday - gt.tm_yday;
  if (lt.tm_year != gt.tm_year)
    days = lt.tm_year > gt.tm_year ? 1 : -1;
  const bool dst = lt.tm_isdst > 0;
  const int minutes = (days * 24 + lt.tm_hour - gt.tm_hour) * 60 + lt.tm_min - gt.tm_min - (dst ? 60 : 0);
  d[4] = dst ? 1 : 0;
  d[5] = (uint8_t) (int8_t) (minutes / 15);
  ESP_LOGD(TAG, "Hora enviada: %02d:%02d (huso %d min, verano %s)", lt.tm_hour, lt.tm_min, minutes, YESNO(dst));
  this->enqueue_(MSG_SET_TIME, d);
  this->time_sent_ = true;
  this->last_time_sent_ = millis();
}

// ---------------------------------------------------------------- recepcion

void CointraStm::handle_byte_(uint8_t b) {
  switch (this->rx_step_) {
    case RX_SYNC:
      if (b == SYNC)
        this->rx_step_ = RX_LEN;
      break;
    case RX_LEN:
      if (b > sizeof(this->rx_buf_)) {
        this->rx_step_ = RX_SYNC;
        break;
      }
      this->rx_len_ = b;
      this->rx_step_ = RX_TYPE;
      break;
    case RX_TYPE:
      this->rx_type_ = b;
      this->rx_pos_ = 0;
      this->rx_step_ = this->rx_len_ ? RX_DATA : RX_CRC;
      break;
    case RX_DATA:
      this->rx_buf_[this->rx_pos_++] = b;
      if (this->rx_pos_ >= this->rx_len_)
        this->rx_step_ = RX_CRC;
      break;
    case RX_CRC: {
      uint8_t crc = crc_update(0xA5, SYNC);
      crc = crc_update(crc, this->rx_len_);
      crc = crc_update(crc, this->rx_type_);
      for (uint8_t i = 0; i < this->rx_len_; i++)
        crc = crc_update(crc, this->rx_buf_[i]);
      this->rx_step_ = RX_SYNC;
      if (crc != b) {
        ESP_LOGW(TAG, "CRC incorrecto en 0x%02X (calculado %02X, recibido %02X)", this->rx_type_, crc, b);
        this->write_frame_(MSG_NAK, nullptr, 0);
        break;
      }
      this->handle_frame_(this->rx_type_, this->rx_buf_, this->rx_len_);
      break;
    }
  }
}

void CointraStm::handle_frame_(uint8_t type, const uint8_t *data, uint8_t len) {
  if (type == MSG_ACK) {
    if (this->tx_waiting_) {
      this->tx_queue_.pop_front();
      this->tx_waiting_ = false;
      this->tx_tries_ = 0;
      this->tx_last_done_ = millis();
    }
    return;
  }
  if (type == MSG_NAK) {
    ESP_LOGW(TAG, "NAK del STM32");
    if (this->tx_waiting_)
      this->tx_sent_at_ = millis() - ACK_TIMEOUT_MS;  // reintento inmediato
    return;
  }

  // Toda trama valida se confirma.
  this->write_frame_(MSG_ACK, nullptr, 0);
  if (this->log_frames_) {
    ESP_LOGD(TAG, "RX 0x%02X (%u): %s", type, len, hex(data, len));
  }

  switch (type) {
    case MSG_STM_INIT_INFO:
      ESP_LOGI(TAG, "El STM32 se ha presentado");
      // Tambien si se vuelve a presentar (se ha reiniciado el solo): se le manda todo otra
      // vez, y la hora en cuanto pase por loop().
      this->init_done_ = true;
      this->time_sent_ = false;
      this->last_wifi_status_ = millis();
      this->request_vars();
      this->send_wifi_status_();
      break;
    case MSG_WIFI_STATUS_REQ:
      this->send_wifi_status_();
      break;
    case MSG_NETIF_INFO_REQ:
      this->send_netif_info_();
      break;
    case MSG_WIFI_STA_CFG_REQ:
      this->send_sta_cfg_();
      break;
    case MSG_SET_VAR:
      this->handle_set_var_(data, len);
      break;
    case MSG_SET_INSTRUCTION:
      this->handle_instruction_(data, len);
      break;
    case MSG_WIFI_PROV_REQ:
      ESP_LOGI(TAG, "El teclado pide emparejar el WiFi: no aplica con ESPHome");
      break;
    case MSG_RESET_DEFAULT:
      ESP_LOGW(TAG, "El STM32 pide valores de fabrica: se ignora");
      break;
    default:
      ESP_LOGD(TAG, "Mensaje 0x%02X sin tratar", type);
      break;
  }
}

void CointraStm::apply_var_(StmState &s, uint8_t index, const uint8_t *v, uint8_t len) {
  auto u8 = [&]() -> uint8_t { return len >= 1 ? v[0] : 0; };
  auto u16 = [&]() -> uint16_t { return len >= 2 ? rd16(v) : u8(); };
  auto u32 = [&]() -> uint32_t { return len >= 4 ? rd32(v) : u16(); };
  switch (index) {
    case VAR_TS: s.ts = (int16_t) u16(); break;
    case VAR_HEAT: s.heat = u8(); break;
    case VAR_ON: s.on = u8(); break;
    case VAR_EASY: s.easy = u8(); break;
    case VAR_MODE: s.mode = u8(); break;
    case VAR_TC: s.tc = (int16_t) u16(); break;
    case VAR_DTE: s.dte = (int16_t) u16(); break;
    case VAR_TA: s.ta = (int16_t) u16(); break;
    case VAR_MEND: s.mend = u32(); break;
    case VAR_TM: s.tm = (int16_t) u16(); break;
    case VAR_MAN: s.man = u16(); break;
    case VAR_TSET: s.tset = (int16_t) u16(); break;
    case VAR_ERR: s.err = u16(); break;
    case VAR_WINE: s.wine = u8(); break;
    case VAR_WINS: s.wins = u8(); break;
    case VAR_ADAPE: s.adape = u8(); break;
    case VAR_ADAPS: s.adaps = u8(); break;
    case VAR_DTS: s.dts = u16(); break;
    // Bloqueo y limite: un byte; en los informes el siguiente es relleno (0x55).
    case VAR_LOCK: s.lock = u8(); break;
    case VAR_TIME: s.time = u32(); break;
    case VAR_LIGHT: s.light = u8(); break;
    case VAR_LIGHTT: s.lightt = u8(); break;
    case VAR_P: s.p = u16(); break;
    case VAR_LP: s.lp = u8(); break;
    default: break;
  }
}

void CointraStm::handle_set_var_(const uint8_t *data, uint8_t len) {
  // El STM32 avisa de un cambio hecho en el teclado: hora (4) + variable (4) + valor.
  if (len < 9) {
    ESP_LOGW(TAG, "SET_VAR corto (%u)", len);
    return;
  }
  const uint32_t index = rd32(data + 4);
  ESP_LOGI(TAG, "El STM32 cambia la variable %u (%u bytes): %s", (unsigned) index, len - 8,
           hex(data + 8, len - 8));
  if (index > 0xFF)
    return;
  for (StmState *s : {&this->state_, &this->reported_})
    apply_var_(*s, (uint8_t) index, data + 8, len - 8);
  this->notify_();
  // Un ajuste tocado en el teclado: se confirma con los informes sin esperar al refresco.
  // Las variables que el STM32 cambia por su cuenta no lo necesitan.
  if (index != VAR_TS && index != VAR_HEAT && index != VAR_TSET && index != VAR_TIME)
    this->refresh_soon_();
}

void CointraStm::handle_instruction_(const uint8_t *data, uint8_t len) {
  if (len < 8)
    return;
  const uint32_t instr = rd32(data + 4);
  if (instr == 1) {  // INSTRUCTION_REPORT_VAR_1: 8 + 72 bytes
    if (len < 0x20) {
      ESP_LOGW(TAG, "Informe 1 corto (%u)", len);
      return;
    }
    for (StmState *st : {&this->state_, &this->reported_}) {
      StmState &s = *st;
      s.ts = (int16_t) rd16(data + 0x08);
      s.heat = data[0x0A];
      s.on = data[0x0B];
      s.easy = data[0x0C];
      s.mode = data[0x0D];
      s.tc = (int16_t) rd16(data + 0x0E);
      s.dte = (int16_t) rd16(data + 0x10);
      s.ta = (int16_t) rd16(data + 0x12);
      s.mend = rd32(data + 0x14);
      s.tm = (int16_t) rd16(data + 0x18);
      s.man = rd16(data + 0x1A);
      s.tset = (int16_t) rd16(data + 0x1C);
      s.err = rd16(data + 0x1E);
      s.valid = true;
    }
    this->last_report_ = millis();
    if (this->link_ == LINK_LOST)
      ESP_LOGI(TAG, "El STM32 vuelve a informar");
    this->link_ = LINK_OK;
    this->notify_();
  } else if (instr == 2) {  // INSTRUCTION_REPORT_VAR_2: 8 + 68 bytes
    if (len < 0x4C) {
      ESP_LOGW(TAG, "Informe 2 corto (%u)", len);
      return;
    }
    for (StmState *st : {&this->state_, &this->reported_}) {
      StmState &s = *st;
      s.wine = data[0x2C];
      s.wins = data[0x2D];
      s.adape = data[0x2E];
      s.adaps = data[0x2F];
      s.dts = rd16(data + 0x30);
      s.lock = data[0x32];  // un byte; el siguiente es relleno (llega 0x55)
      s.time = rd32(data + 0x34);
      s.light = data[0x38];
      s.lightt = data[0x39];
      memcpy(s.sw, data + 0x3A, 14);
      s.sw[14] = 0;
      s.p = rd16(data + 0x48);
      s.lp = data[0x4A];  // porcentaje, un byte; el siguiente es relleno
      s.valid2 = true;
    }
    this->notify_();
  } else {
    // Al cambiar de modo en el teclado el STM32 no manda la variable, sino una orden:
    // 3 ajustes, 4 manual, 5 antihielo, 6 eco, 7 confort, 8 programa, 10 horarios (numeros
    // sacados del firmware original). La 11 la manda el solo con el consumo de la ultima
    // hora. No se interpreta la carga: se piden los informes para verlo enseguida, sin
    // esperar al refresco periodico.
    ESP_LOGI(TAG, "Orden %u del STM32: se piden las variables", (unsigned) instr);
    this->refresh_soon_();
  }
}

void CointraStm::notify_() {
  for (auto &cb : this->callbacks_)
    cb();
}

}  // namespace cointra_stm
}  // namespace esphome
