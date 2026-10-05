// Minimal QMI8658 accelerometer reader for Clawdin (ESP-IDF, new I2C master
// driver). Only the accelerometer is enabled (+-4 g, 62.5 Hz); the gyroscope
// stays off to save power. Unlike xiaozhi's I2cDevice it never aborts: if
// the chip does not answer, Init() returns false and the face simply does not
// get IMU events.
#pragma once

#include <driver/i2c_master.h>
#include <esp_err.h>

#include <cstddef>
#include <cstdint>

namespace clawdin {

class Qmi8658 {
public:
    explicit Qmi8658(i2c_master_bus_handle_t bus) : bus_(bus) {}
    ~Qmi8658();

    // Probes 0x6B and 0x6A, checks WHO_AM_I (0x05) and enables the accelerometer.
    bool Init();
    bool present() const { return dev_ != nullptr; }
    uint8_t address() const { return addr_; }

    // Acceleration in g. Returns false on I2C errors.
    bool ReadAccel(float* x, float* y, float* z);

private:
    esp_err_t WriteReg(uint8_t reg, uint8_t value);
    esp_err_t ReadRegs(uint8_t reg, uint8_t* buffer, size_t length);

    i2c_master_bus_handle_t bus_;
    i2c_master_dev_handle_t dev_ = nullptr;
    uint8_t addr_ = 0;
    float lsb_per_g_ = 8192.0f;  // +-4 g
};

}  // namespace clawdin
