#include "board.h"
#include "device_key.h"
#include "design.h"
#include "esp_random.h"
#include "esp_netif_sntp.h"
#include "mbedtls/md.h"
#include "mbedtls/gcm.h"
#include "mbedtls/sha256.h"
#include <algorithm>
#include <atomic>
#include <ctime>

namespace {
constexpr char version[] = "SDC2 Starter V" APP_RELEASE;
uint8_t nonce[16], packet[4112];
uint32_t sequence=0;
std::atomic<uint32_t> frames{0};
std::atomic<bool> persistent{false}, returnRequested{false};
SemaphoreHandle_t gate;
bool redraw=true;
char previous[33]="stock";

bool mac(const uint8_t *bytes, size_t len, uint8_t *digest) {
    auto *info=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return info && mbedtls_md_hmac(info,playerKey,sizeof(playerKey),bytes,len,digest)==0;
}
#include "update.h"

uint16_t blend(int color,int alpha=255) {
    auto channel=[=](int shift) {
        return (((color>>shift)&255)*alpha+((face::bg>>shift)&255)*(255-alpha)+127)/255;
    };
    return __builtin_bswap16(((channel(16)&248)<<8)|((channel(8)&252)<<3)|(channel(0)>>3));
}

bool paint(time_t now) {
    using namespace face;
    if (!beginRows()) return false;
    struct tm t{};
    localtime_r(&now,&t);
    const bool valid=now>1700000000;
    const int digit[]={t.tm_hour/10,t.tm_hour%10,t.tm_min/10,t.tm_min%10};
    const uint16_t base=blend(bg), bright=blend(accent), dim=blend(0x344952);
    static uint16_t row[240];
    for(int line=0;line<240;++line) {
        std::fill_n(row,240,base);
        auto mask=[&](const uint8_t *p,int left,int top,int width,int height,int rgb) {
            if (line<top || line>=top+height) return;
            p+=(line-top)*width;
            for (int x=0;x<width;++x) if(p[x]) row[left+x]=blend(rgb,p[x]);
        };
        mask(label+(valid?0:150*20),45,25,150,20,accent);
        for(int i=0;i<4;++i) mask(digits+(valid?digit[i]:10)*w*h,pos[i],y,w,h,fg);
        for(int dot:{cy-10,cy+10})
            for(int dx=-4;dx<=4;dx++)
                if(dx*dx+(line-dot)*(line-dot)<=16) row[120+dx]=bright;
        mask(face::text,8,ty,224,mh,fg);
        if(line>=213 && line<=218)
            for(int i=0;i<60;++i)
                if(line<=215 || i%5==0) row[30+3*i]=row[31+3*i]=valid && i<=t.tm_sec?bright:dim;
        if(!sendRow(row)) return false;
    }
    return true;
}

esp_err_t status(httpd_req_t *req) {
    char hex[33], body[300];
    for(int i=0;i<16;++i) std::snprintf(hex+2*i,3,"%02x",nonce[i]);
    std::snprintf(body,sizeof(body),
        "%s\n%s\nboot=%s seq=%lu frames=%lu utc=%lu slot=%d previous=%s recovery_ok=%u\n",
        version,persistent.load()?"AUTONOMOUS":"STARTING",hex,(unsigned long)sequence,
        (unsigned long)frames.load(),(unsigned long)time(nullptr),runningSlot,previous,unsigned(recoveryValid.load()));
    httpd_resp_set_type(req,"text/plain; charset=utf-8");
    httpd_resp_set_hdr(req,"Cache-Control","no-store");
    return httpd_resp_sendstr(req,body);
}

esp_err_t requestReturn(httpd_req_t *req) {
    uint8_t body[67], digest[32];
    if(!persistent || restarting || returnRequested || !recoveryValid || req->content_len!=sizeof(body)
       || !readExact(req,body,sizeof(body)) || !mac(body,35,digest)) return ESP_FAIL;
    unsigned diff=0;
    for(int i=0;i<32;i++) diff|=digest[i]^body[35+i];
    if(diff || memcmp(body,nonce,16) || sequence==UINT32_MAX || be32(body+16)!=sequence+1 ||
       memcmp(body+20,"RETURN_TO_STOCK",15)) return ESP_FAIL;
    ++sequence;
    auto result=httpd_resp_sendstr(req,"RETURN REQUESTED");
    returnRequested=true;
    return result;
}

bool serve() {
    httpd_config_t cfg=HTTPD_DEFAULT_CONFIG();
    cfg.max_open_sockets=3;
    cfg.stack_size=10240;
    cfg.recv_wait_timeout=cfg.send_wait_timeout=4;
    cfg.lru_purge_enable=true;
    httpd_handle_t http=nullptr;
    if(httpd_start(&http,&cfg)!=ESP_OK) return false;
    auto route=[&](const char *path,httpd_method_t method,esp_err_t (*fn)(httpd_req_t*)) {
        httpd_uri_t uri{};
        uri.uri=path; uri.method=method; uri.handler=fn;
        return httpd_register_uri_handler(http,&uri)==ESP_OK;
    };
    return route("/version",HTTP_GET,status) && route("/firmware",HTTP_POST,updateApp)
        && route("/return",HTTP_POST,requestReturn);
}
}

extern "C" void app_main() {
    BootSlots slots;
    auto layout=slots.layout();
    if(!isStockLayout(layout)) {
        if(startDisplay()) draw(Return::layout,"CHECK BOARD",0);
        return;
    }
    runningSlot=layout.running;
    const auto *other=slots.app[1-runningSlot];
    esp_partition_pos_t pos{other->address,other->size};
    esp_image_metadata_t metadata{};
    recoveryValid=esp_image_verify(ESP_IMAGE_VERIFY,&pos,&metadata)==ESP_OK;
    esp_app_desc_t desc{};
    if(!recoveryValid) strcpy(previous,"invalid");
    else if(esp_ota_get_partition_description(other,&desc)==ESP_OK &&
            !strncmp(desc.project_name,esp_app_get_description()->project_name,sizeof(desc.project_name)))
        memcpy(previous,desc.version,32);
    auto restore=[&]() {
        if(recoveryValid && armReturn(slots)==Return::ready) esp_restart();
    };
    gate=xSemaphoreCreateMutex();
    if(!gate || !startDisplay()) { restore(); return; }
    setenv("TZ","KST-9",1);
    tzset();
    if(!paint(time(nullptr))) { restore(); return; }
    auto *sta=joinSavedNetwork();
    esp_fill_random(nonce,sizeof(nonce));
    if(!sta || !serve()) { restore(); return; }
    bool ntp=false;
    const int64_t started=esp_timer_get_time();
    time_t painted=-1;
    while(true) {
        if(restarting) { vTaskDelay(pdMS_TO_TICKS(700)); esp_restart(); }
        if(returnRequested.exchange(false)) { vTaskDelay(pdMS_TO_TICKS(300)); restore(); }
        if(!ntp && esp_netif_is_netif_up(sta)) {
            esp_netif_ip_info_t ip{};
            if(esp_netif_get_ip_info(sta,&ip)==ESP_OK && ip.ip.addr) {
                esp_sntp_config_t cfg=ESP_NETIF_SNTP_DEFAULT_CONFIG_MULTIPLE(2,
                    ESP_SNTP_SERVER_LIST("time.google.com","kr.pool.ntp.org"));
                ntp=esp_netif_sntp_init(&cfg)==ESP_OK;
            }
        }
        if(!transferring && xSemaphoreTake(gate,pdMS_TO_TICKS(100))==pdTRUE) {
            time_t now=time(nullptr);
            if(redraw || now!=painted) {
                if(!paint(now)) { xSemaphoreGive(gate); restore(); return; }
                ++frames;
                painted=now;
                redraw=false;
            }
            xSemaphoreGive(gate);
        }
        if(!persistent && esp_timer_get_time()-started>=15000000 && frames) {
            esp_ota_img_states_t state{};
            if(slots.selected()==runningSlot && esp_ota_mark_app_valid_cancel_rollback()==ESP_OK &&
               esp_ota_get_state_partition(slots.app[runningSlot],&state)==ESP_OK && state==ESP_OTA_IMG_VALID)
                persistent=true;
            else { restore(); return; }
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}
