#include "board.h"
namespace {
constexpr char version[] = "SDC2 Probe V0.1";
const char *message = "NOT READY";

esp_err_t versionPage(httpd_req_t *req) {
    char response[108];
    std::snprintf(response, sizeof(response), "%s\n%s\n", version, message);
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, response);
}

bool serveVersion() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.max_open_sockets = 3;
    config.lru_purge_enable = true;
    httpd_handle_t server = nullptr;
    if (httpd_start(&server, &config) != ESP_OK) return false;
    httpd_uri_t page{};
    page.method = HTTP_GET;
    page.handler = versionPage;
    page.uri = "/version";
    if (httpd_register_uri_handler(server, &page) != ESP_OK) return false;
    page.uri = "/";
    return httpd_register_uri_handler(server, &page) == ESP_OK;
}

void restart(void *) {
    esp_restart();
}
}

extern "C" void app_main() {
    // Arm a one-shot return as soon as IDF hands us control. Nothing here can
    // recover a failure in the original updater or before this point.
    BootSlots slots;
    const Return state = armReturn(slots);
    const bool armed = state == Return::ready;
    const int64_t deadline = esp_timer_get_time() + durationUs;
    if (armed) {
        message = "RETURN ARMED";
        esp_timer_handle_t timer = nullptr;
        esp_timer_create_args_t args{};
        args.callback = restart;
        args.name = "return";
        if (esp_timer_create(&args, &timer) != ESP_OK ||
            esp_timer_start_once(timer, durationUs) != ESP_OK) esp_restart();
    } else {
        message = state == Return::layout ? "LAYOUT ERROR" :
                  state == Return::image ? "IMAGE ERROR" : "RETURN ERROR";
    }

    const bool screen = startDisplay();
    if (screen) draw(state, "STARTING", durationUs / 1000000);
    esp_netif_t *sta = state == Return::layout ? nullptr : joinSavedNetwork();
    const bool http = sta && serveVersion();

    int64_t nextFrame = 0;
    while (true) {
        const int64_t now = esp_timer_get_time();
        if (armed && now >= deadline) {
            esp_restart();
        }
        if (screen && now >= nextFrame) {
            char status[24];
            esp_netif_ip_info_t ip{};
            if (!sta) {
                std::snprintf(status, sizeof(status), "WIFI OFF");
            } else if (!http) {
                std::snprintf(status, sizeof(status), "HTTP ERROR");
            } else if (esp_netif_get_ip_info(sta, &ip) == ESP_OK && ip.ip.addr && esp_netif_is_netif_up(sta)) {
                std::snprintf(status, sizeof(status), IPSTR, IP2STR(&ip.ip));
            } else {
                std::snprintf(status, sizeof(status), "JOINING WIFI");
            }
            draw(state, status, armed ? unsigned((deadline - now + 999999) / 1000000) : 0);
            nextFrame = now + 1000000;
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}
