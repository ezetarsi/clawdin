#include "qmi8658.h"

#include <esp_log.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#define TAG "Qmi8658"

namespace clawdin {

namespace {
// Register map (QMI8658 datasheet).
constexpr uint8_t kRegWhoAmI = 0x00;  // reads 0x05
constexpr uint8_t kRegCtrl1 = 0x02;   // bit 6: address auto increment
constexpr uint8_t kRegCtrl2 = 0x03;   // accel: [6:4] full scale, [3:0] ODR
constexpr uint8_t kRegCtrl7 = 0x08;   // bit 0: accel enable, bit 1: gyro enable
constexpr uint8_t kRegAxL = 0x35;     // AX_L .. AZ_H, little endian
constexpr uint8_t kRegReset = 0x60;   // write 0xB0 for a soft reset
constexpr uint8_t kWhoAmIValue = 0x05;
constexpr uint8_t kCtrl2Accel4g62Hz = (0x1 << 4) | 0x7;
constexpr int kTimeoutMs = 50;
}  // namespace

Qmi8658::~Qmi8658() {
    if (dev_ != nullptr) {
        i2c_master_bus_rm_device(dev_);
    }
}

esp_err_t Qmi8658::WriteReg(uint8_t reg, uint8_t value) {
    const uint8_t buffer[2] = {reg, value};
    return i2c_master_transmit(dev_, buffer, sizeof(buffer), kTimeoutMs);
}

esp_err_t Qmi8658::ReadRegs(uint8_t reg, uint8_t* buffer, size_t length) {
    return i2c_master_transmit_receive(dev_, &reg, 1, buffer, length, kTimeoutMs);
}

bool Qmi8658::Init() {
    if (bus_ == nullptr) {
        return false;
    }
    const uint8_t candidates[] = {0x6B, 0x6A};
    for (uint8_t addr : candidates) {
        if (i2c_master_probe(bus_, addr, kTimeoutMs) != ESP_OK) {
            continue;
        }
        i2c_device_config_t cfg = {};
        cfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        cfg.device_address = addr;
        cfg.scl_speed_hz = 400 * 1000;
        if (i2c_master_bus_add_device(bus_, &cfg, &dev_) != ESP_OK) {
            dev_ = nullptr;
            continue;
        }
        uint8_t who = 0;
        if (ReadRegs(kRegWhoAmI, &who, 1) == ESP_OK && who == kWhoAmIValue) {
            addr_ = addr;
            break;
        }
        i2c_master_bus_rm_device(dev_);
        dev_ = nullptr;
    }
    if (dev_ == nullptr) {
        ESP_LOGW(TAG, "QMI8658 not found: no IMU gestures (shake, pickup, pocket)");
        return false;
    }

    WriteReg(kRegReset, 0xB0);
    vTaskDelay(pdMS_TO_TICKS(20));
    bool ok = WriteReg(kRegCtrl1, 0x40) == ESP_OK;  // auto increment, little endian
    ok = ok && WriteReg(kRegCtrl2, kCtrl2Accel4g62Hz) == ESP_OK;
    ok = ok && WriteReg(kRegCtrl7, 0x01) == ESP_OK;  // accelerometer only
    if (!ok) {
        ESP_LOGW(TAG, "QMI8658 at 0x%02X did not accept the configuration", addr_);
        i2c_master_bus_rm_device(dev_);
        dev_ = nullptr;
        return false;
    }
    ESP_LOGI(TAG, "QMI8658 ready at 0x%02X (accel +-4 g, 62.5 Hz)", addr_);
    return true;
}

bool Qmi8658::ReadAccel(float* x, float* y, float* z) {
    if (dev_ == nullptr) {
        return false;
    }
    uint8_t raw[6];
    if (ReadRegs(kRegAxL, raw, sizeof(raw)) != ESP_OK) {
        return false;
    }
    const int16_t ax = static_cast<int16_t>(raw[0] | (raw[1] << 8));
    const int16_t ay = static_cast<int16_t>(raw[2] | (raw[3] << 8));
    const int16_t az = static_cast<int16_t>(raw[4] | (raw[5] << 8));
    *x = ax / lsb_per_g_;
    *y = ay / lsb_per_g_;
    *z = az / lsb_per_g_;
    return true;
}

}  // namespace clawdin
