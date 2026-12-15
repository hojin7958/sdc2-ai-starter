// Included inside the starter namespace. Only the inactive application slot is accessible.
// Authenticated request: boot nonce | seq | command | random salt | size | image SHA | old SHA | MAC.
constexpr size_t headerSize=108, requestSize=140, blockSize=2048;
std::atomic<bool> restarting{false};
std::atomic<bool> transferring{false};
std::atomic<bool> recoveryValid{false};
// HTTP handlers run serially. Pause display writes while using the flash.

struct QuietTransfer {
    bool locked=false;
    int64_t deadline=0;
    QuietTransfer() {
        transferring=true;
        locked=xSemaphoreTake(gate,pdMS_TO_TICKS(1500))==pdTRUE;
        deadline=esp_timer_get_time()+120000000LL;
    }
    ~QuietTransfer() {
        if (locked) { redraw=true; xSemaphoreGive(gate); }
        transferring=false;
    }
    bool expired() const { return esp_timer_get_time()>=deadline; }
};

int runningSlot=-1;

uint32_t be32(const uint8_t *p) {
    return uint32_t(p[0])<<24 | uint32_t(p[1])<<16 | uint32_t(p[2])<<8 | p[3];
}

bool readExact(httpd_req_t *req, uint8_t *out, size_t count) {
    while (count) {
        int n=httpd_req_recv(req,reinterpret_cast<char*>(out),count);
        if (n<=0) return false;
        out+=n;
        count-=n;
    }
    return true;
}

struct Hash {
    mbedtls_sha256_context ctx;
    Hash() { mbedtls_sha256_init(&ctx); }
    ~Hash() { mbedtls_sha256_free(&ctx); }
    bool start() { return mbedtls_sha256_starts(&ctx,0)==0; }
    bool add(size_t n) { return mbedtls_sha256_update(&ctx,packet,n)==0; }
    bool matches(const uint8_t *digest) {
        uint8_t out[32];
        return mbedtls_sha256_finish(&ctx,out)==0 && !memcmp(out,digest,32);
    }
};

struct Channel {
    mbedtls_gcm_context gcm;
    Channel() { mbedtls_gcm_init(&gcm); }
    ~Channel() {
        explicit_bzero(packet,sizeof(packet));
        mbedtls_gcm_free(&gcm);
    }
    bool begin(const uint8_t *header) {
        // Domain separation from request authentication, unique session per transfer.
        uint8_t material[headerSize+4], key[32];
        memcpy(material,"OTA6",4);
        memcpy(material+4,header,headerSize);
        if (!mac(material,sizeof(material),key)) return false;
        int rc=mbedtls_gcm_setkey(&gcm,MBEDTLS_CIPHER_ID_AES,key,256);
        explicit_bzero(key,sizeof(key));
        return rc==0;
    }
    bool block(httpd_req_t *req, uint32_t offset, size_t n, bool send) {
        uint8_t iv[12]={};
        for (int i=0;i<4;i++) iv[11-i]=offset>>(8*i);
        uint8_t *wire=packet+blockSize;
        if (send) {
            return !mbedtls_gcm_crypt_and_tag(&gcm,MBEDTLS_GCM_ENCRYPT,n,iv,12,nullptr,0,
                        packet,wire,16,wire+n) &&
                   httpd_resp_send_chunk(req,reinterpret_cast<char*>(wire),n+16)==ESP_OK;
        }
        return readExact(req,wire,n+16) &&
               !mbedtls_gcm_auth_decrypt(&gcm,n,iv,12,nullptr,0,wire+n,16,wire,packet);
    }
};

esp_err_t updateApp(httpd_req_t *req) {
    uint8_t header[requestSize], digest[32];
    if (!persistent.load() || restarting || returnRequested || req->content_len<requestSize ||
        !readExact(req,header,sizeof(header)) || !mac(header,headerSize,digest)) return ESP_FAIL;
    unsigned diff=0;
    for (unsigned i=0;i<32;i++) diff|=digest[i]^header[headerSize+i];
    if (diff || memcmp(header,nonce,16) || sequence==UINT32_MAX || be32(header+16)!=sequence+1)
        return httpd_resp_send_err(req,HTTPD_403_FORBIDDEN,"Rejected");
    const bool backup=!memcmp(header+20,"SAVE",4);
    const size_t size=be32(header+40);
    BootSlots slots;
    const auto layout=slots.layout();
    if (!isStockLayout(layout) || slots.selected()!=layout.running ||
        size<288 || size>slotSize || (backup ? (size!=slotSize || req->content_len!=requestSize) :
        (memcmp(header+20,"LOAD",4) || req->content_len!=requestSize+size+16*((size+blockSize-1)/blockSize))))
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Invalid request");
    QuietTransfer quiet;
    if (!quiet.locked) return ESP_FAIL;
    ++sequence;
    const auto part=slots.app[1-layout.running];
    Channel channel;
    Hash sha;
    if (!channel.begin(header) || !sha.start()) return ESP_FAIL;
    if (backup) httpd_resp_set_type(req,"application/octet-stream");
    for (size_t i=0;i<slotSize;i+=blockSize) {
        if (quiet.expired()) return ESP_FAIL;
        if (!(i%32768)) vTaskDelay(1);
        if (esp_partition_read(part,i,packet,blockSize)!=ESP_OK) return ESP_FAIL;
        if (backup ? !channel.block(req,i,blockSize,true) : !sha.add(blockSize)) return ESP_FAIL;
    }
    if (backup) return httpd_resp_send_chunk(req,nullptr,0);
    if (!sha.matches(header+76) || !sha.start())
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Backup mismatch");
    esp_ota_handle_t handle=0;
    for (size_t pos=0;pos<size;pos+=blockSize) {
        size_t n=std::min(blockSize,size-pos);
        if (quiet.expired() || !channel.block(req,pos,n,false) || !sha.add(n)) {
            if (pos) esp_ota_abort(handle);
            return ESP_FAIL;
        }
        if (!pos) {
            esp_app_desc_t desc{};
            memcpy(&desc,packet+32,sizeof(desc));
            if (packet[0]!=0xe9 || packet[12]!=12 || packet[13]!=0 ||
                desc.magic_word!=ESP_APP_DESC_MAGIC_WORD ||
                strncmp(desc.project_name,esp_app_get_description()->project_name,sizeof(desc.project_name)) ||
                !strncmp(desc.version,esp_app_get_description()->version,sizeof(desc.version)) ||
                esp_ota_begin(part,OTA_WITH_SEQUENTIAL_WRITES,&handle)!=ESP_OK) return ESP_FAIL;
            recoveryValid=false;
        }
        if (esp_ota_write(handle,packet,n)!=ESP_OK) { esp_ota_abort(handle); return ESP_FAIL; }
        vTaskDelay(1);
    }
    if (!sha.matches(header+44)) { esp_ota_abort(handle); return ESP_FAIL; }
    if (esp_ota_end(handle)!=ESP_OK || !slots.selectVerified(1-layout.running) ||
        slots.selected()!=1-layout.running) return ESP_FAIL;
    restarting=true;
    return httpd_resp_sendstr(req,"REBOOT");
}
