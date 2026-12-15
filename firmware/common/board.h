#pragma once
#include "display.h"
#include "esp_ota_ops.h"
#include "esp_flash.h"
#include "esp_image_format.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_http_server.h"
#include "esp_wifi.h"
#include "nvs_flash.h"
#include "driver/gpio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <cstdio>
#include <cstring>
#include <strings.h>

using namespace probe;
namespace {
static_assert(CONFIG_IDF_TARGET_ESP32C2 && CONFIG_XTAL_FREQ == 26);
static_assert(CONFIG_MMU_PAGE_SIZE == 65536);
Region region(const esp_partition_t *p) {
    return p ? Region{p->address, p->size} : Region{};
}

struct BootSlots {
    const esp_partition_t *app[2] = {
        esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, nullptr),
        esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_1, nullptr)
    };

    int index(const esp_partition_t *p) const {
        if (p && p == app[0]) return 0;
        if (p && p == app[1]) return 1;
        return -1;
    }

    Layout layout() const {
        uint32_t size = 0;
        if (esp_flash_get_physical_size(nullptr, &size) != ESP_OK) return {};
        auto data = [](esp_partition_subtype_t subtype) {
            return region(esp_partition_find_first(ESP_PARTITION_TYPE_DATA, subtype, nullptr));
        };
        return {size, data(ESP_PARTITION_SUBTYPE_DATA_NVS), data(ESP_PARTITION_SUBTYPE_DATA_OTA),
                {region(app[0]), region(app[1])}, data(ESP_PARTITION_SUBTYPE_DATA_SPIFFS),
                index(esp_ota_get_running_partition())};
    }

    bool isOtherApp(int i) const {
        esp_image_header_t h{};
        if (esp_partition_read(app[i], 0, &h, sizeof(h)) != ESP_OK ||
            h.magic != ESP_IMAGE_HEADER_MAGIC || h.chip_id != ESP_CHIP_ID_ESP32C2) return false;
        esp_app_desc_t desc{};
        if (esp_ota_get_partition_description(app[i], &desc) != ESP_OK) return false;
        return std::strncmp(desc.project_name, esp_app_get_description()->project_name,
                            sizeof(desc.project_name)) != 0 ||
               strncmp(desc.version,esp_app_get_description()->version,sizeof(desc.version)) != 0;
    }

    bool selectVerified(int i) const {
        return esp_ota_set_boot_partition(app[i]) == ESP_OK;
    }
    int selected() const { return index(esp_ota_get_boot_partition()); }
};



void wifiEvent(void *, esp_event_base_t, int32_t, void *) {
    esp_wifi_connect();
}

esp_netif_t *joinSavedNetwork() {
    // Never erase NVS on a schema or storage error. Use the driver's saved
    // station configuration and keep subsequent mode changes in RAM.
    if (nvs_flash_init() != ESP_OK || esp_netif_init() != ESP_OK ||
        esp_event_loop_create_default() != ESP_OK) return nullptr;
    esp_netif_t *sta = esp_netif_create_default_wifi_sta();
    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    if (!sta || esp_wifi_init(&config) != ESP_OK) return nullptr;
    wifi_config_t saved{};
    const bool configured = esp_wifi_get_config(WIFI_IF_STA, &saved) == ESP_OK &&
                            saved.sta.ssid[0] &&
                            esp_wifi_set_storage(WIFI_STORAGE_RAM) == ESP_OK &&
                            esp_wifi_set_mode(WIFI_MODE_STA) == ESP_OK &&
                            esp_wifi_set_config(WIFI_IF_STA, &saved) == ESP_OK;
    explicit_bzero(&saved, sizeof(saved));
    if (!configured || esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
                                                wifiEvent, nullptr) != ESP_OK ||
        esp_wifi_start() != ESP_OK || esp_wifi_connect() != ESP_OK) return nullptr;
    return sta;
}

}
