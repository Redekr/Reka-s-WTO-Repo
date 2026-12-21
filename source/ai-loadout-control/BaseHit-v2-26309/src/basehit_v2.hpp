#pragma once
#include <cstdint>
#include <cstdio>
#include <cmath>
#include <mutex>

// Use the same payload-free transport as AirCrash. Seven indexed hex digits
// carry 0..100000000 plus the finish bit. The eighth checks the source ID
// and digits. Only the per-actor commit can award credit.
namespace basehit_v2 {
inline std::recursive_mutex send_lock;
template<class Send>
bool publish(uint32_t eid, double fraction, Send send) {
    if (!eid || !std::isfinite(fraction) || fraction == 0 || std::abs(fraction) > 1) return false;
    const auto scaled = static_cast<uint32_t>(std::abs(fraction) * 100000000.0 + 0.5);
    const uint32_t word = (scaled ? scaled : 1u) | (fraction < 0 ? 0x8000000u : 0u);
    std::lock_guard<std::recursive_mutex> guard(send_lock);
    char event[48]{};
    unsigned check = 0;
    for (unsigned i=0; i<8; ++i) check ^= (eid >> (4*i)) & 15u;
    for (unsigned i=0; i<8; ++i) {
        const unsigned digit = i == 7 ? check : ((word >> (4*i)) & 15u);
        std::snprintf(event, sizeof(event), "WTOFFLINE_BH2_%u_%u", i, digit);
        check ^= digit;
        send(event);
    }
    std::snprintf(event, sizeof(event), "WTOFFLINE_BH2_commit_%08x", static_cast<unsigned>(eid));
    send(event);
    return true;
}
}
