#pragma once
#include <cstdint>

namespace probe {
constexpr uint32_t slotSize = 0xc0000;
constexpr uint32_t flashSize = 0x400000;
constexpr int64_t durationUs = 180LL * 1000000;


enum class Return { ready, layout, image, selection };
struct Region { uint32_t address, size; };
struct Layout {
    uint32_t flash;
    Region nvs, otadata, app[2], storage;
    int running;
};

inline bool matches(Region r, uint32_t address, uint32_t size) {
    return r.address == address && r.size == size;
}

inline bool isStockLayout(const Layout &m) {
    return m.flash == flashSize && (m.running == 0 || m.running == 1)
        && matches(m.nvs, 0x9000, 0x5000) && matches(m.otadata, 0xe000, 0x2000)
        && matches(m.app[0], 0x10000, slotSize) && matches(m.app[1], 0xd0000, slotSize)
        && matches(m.storage, 0x190000, 0x270000);
}

// All flash access is in the adapter. Only IDF's verified boot selection may write.
template<class Slots>
Return armReturn(Slots &slots) {
    const Layout m = slots.layout();
    if (!isStockLayout(m)) return Return::layout;
    const int previous = 1 - m.running;
    if (!slots.isOtherApp(previous)) return Return::image;
    if (!slots.selectVerified(previous) || slots.selected() != previous) return Return::selection;
    return Return::ready;
}

}
