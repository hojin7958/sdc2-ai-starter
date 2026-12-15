#pragma once
#include "return_path.h"
#include <cstdio>
#include <cstring>

namespace probe {
constexpr unsigned width = 240;
constexpr uint16_t ink = 0x08A3;
constexpr uint16_t chalk = 0xffff;
constexpr uint16_t mint = 0x47b6;
constexpr uint16_t amber = 0xfd66;
constexpr uint16_t muted = 0xaddb;

// A fixed 5x7 alphabet. Each number describes one row, most significant dot first.
inline uint8_t dots(char c, int row) {
    constexpr char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.";
    static constexpr uint8_t glyphs[][7] = {
        {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30}, {15,16,16,16,16,16,15},
        {30,17,17,17,17,17,30}, {31,16,16,30,16,16,31}, {31,16,16,30,16,16,16},
        {14,17,16,23,17,17,14}, {17,17,17,31,17,17,17}, {14,4,4,4,4,4,14},
        {7,2,2,2,2,18,12}, {17,18,20,24,20,18,17}, {16,16,16,16,16,16,31},
        {17,27,21,21,17,17,17}, {17,25,25,21,19,19,17}, {14,17,17,17,17,17,14},
        {30,17,17,30,16,16,16}, {14,17,17,17,21,18,13}, {30,17,17,30,20,18,17},
        {15,16,16,14,1,1,30}, {31,4,4,4,4,4,4}, {17,17,17,17,17,17,14},
        {17,17,17,17,17,10,4}, {17,17,17,21,21,21,10}, {17,17,10,4,10,17,17},
        {17,17,10,4,4,4,4}, {31,1,2,4,8,16,31},
        {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14}, {14,17,1,2,4,8,31},
        {30,1,1,14,1,1,30}, {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30},
        {14,16,16,30,17,17,14}, {31,1,2,4,8,8,8}, {14,17,17,14,17,17,14},
        {14,17,17,15,1,1,14}, {0,0,0,0,0,0,4}
    };
    static_assert(sizeof(glyphs) / sizeof(glyphs[0]) == sizeof(alphabet) - 1);
    const char *p = std::strchr(alphabet, c);
    return p && c ? glyphs[p - alphabet][row] : 0;
}

struct Screen {
    const char *network;
    const char *status;
    bool ok;
    char footer[24]{};

    Screen(Return state, const char *ip, unsigned seconds)
        : network(ip), status(state == Return::layout ? "LAYOUT ERROR" :
                            state == Return::image ? "IMAGE ERROR" :
                            state == Return::selection ? "RETURN ERROR" : "BOOT OK"),
          ok(state == Return::ready) {
        if (ok) std::snprintf(footer, sizeof(footer), "RETURN IN %u S", seconds);
        else std::snprintf(footer, sizeof(footer), "NO AUTO RETURN");
    }

    static void label(uint16_t *out, const char *s, unsigned y, unsigned scale, uint16_t rgb) {
        const size_t count = std::strlen(s);
        if (y >= 7 * scale || !count || (6 * count - 1) * scale > width) return;
        unsigned pos = (width - (6 * count - 1) * scale) / 2;
        for (; *s; ++s) {
            uint8_t mask = dots(*s, y / scale);
            for (int bit = 4; bit >= 0; --bit) {
                if (mask & (1U << bit)) {
                    for (unsigned i = 0; i < scale; ++i) out[pos + i] = rgb;
                }
                pos += scale;
            }
            pos += scale;
        }
    }

    void row(uint16_t *out, unsigned y) const {
        for (unsigned x = 0; x < width; ++x) out[x] = ink;
        label(out, "SDC2 TEST", y - 24, 4, chalk);
        label(out, "SDC2 V0.1", y - 66, 2, muted);
        label(out, status, y - 101, ok ? 4 : 3, ok ? mint : amber);
        label(out, network, y - 149, 2, chalk);
        label(out, footer, y - 200, 2, ok ? mint : amber);
    }
};
}
