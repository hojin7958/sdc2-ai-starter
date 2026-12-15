#include "display.h"
#include "screen.h"
#include "driver/spi_master.h"
#include "driver/gpio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <initializer_list>

namespace probe {
namespace {
constexpr auto dc = GPIO_NUM_0, reset = GPIO_NUM_3, light = GPIO_NUM_5;
spi_device_handle_t panel;
bool active;
alignas(4) uint16_t pixels[width];

bool send(bool data, const void *buf, size_t size) {
    if (gpio_set_level(dc, data) != ESP_OK) return false;
    spi_transaction_t transfer{};
    transfer.length = size * 8;
    transfer.tx_buffer = buf;
    return spi_device_polling_transmit(panel, &transfer) == ESP_OK;
}

bool command(uint8_t op, std::initializer_list<uint8_t> args = {}) {
    return send(false, &op, 1) && (!args.size() || send(true, args.begin(), args.size()));
}
}

bool startDisplay() {
    gpio_config_t outputs{};
    outputs.pin_bit_mask = (1ULL << dc) | (1ULL << reset) | (1ULL << light);
    outputs.mode = GPIO_MODE_OUTPUT;
    if (gpio_config(&outputs) != ESP_OK) return false;
    gpio_set_level(light, 1);
    spi_bus_config_t bus{};
    bus.mosi_io_num = GPIO_NUM_2;
    bus.sclk_io_num = GPIO_NUM_1;
    bus.miso_io_num = bus.quadwp_io_num = bus.quadhd_io_num = -1;
    bus.max_transfer_sz = sizeof(pixels);
    if (spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO) != ESP_OK) return false;
    spi_device_interface_config_t lcd{};
    lcd.clock_speed_hz = 20000000;
    lcd.mode = 3;
    lcd.spics_io_num = -1;
    lcd.queue_size = 1;
    if (spi_bus_add_device(SPI2_HOST, &lcd, &panel) != ESP_OK) return false;

    gpio_set_level(reset, 1);
    vTaskDelay(pdMS_TO_TICKS(5));
    gpio_set_level(reset, 0);
    vTaskDelay(pdMS_TO_TICKS(20));
    gpio_set_level(reset, 1);
    vTaskDelay(pdMS_TO_TICKS(150));
    if (!command(0x11)) return false;
    vTaskDelay(pdMS_TO_TICKS(120));
    // ST7789 RGB565, RGB order, inversion enabled. Show panel rows 3..242.
    active = command(0x3a, {0x55}) && command(0x36, {0}) && command(0x21)
          && command(0x13) && command(0x33, {0,0,1,64,0,0}) && command(0x37, {0,3})
          && command(0x29);
    return active;
}

void draw(Return state, const char *network, unsigned seconds) {
    if (!active) return;
    Screen frame(state, network, seconds);
    active = command(0x2a, {0,0,0,239}) && command(0x2b, {0,3,0,242}) && command(0x2c);
    for (unsigned y = 0; active && y < 240; ++y) {
        frame.row(pixels, y);
        for (auto &p : pixels) p = __builtin_bswap16(p);
        active = send(true, pixels, sizeof(pixels));
    }
    if (active) gpio_set_level(light, 0);
}
}

namespace probe {
bool beginRows() {
    return active && command(0x2a, {0,0,0,239}) &&
           command(0x2b, {0,3,0,242}) && command(0x2c);
}
bool sendRow(const uint16_t *row) { return send(true, row, width * 2); }
}
