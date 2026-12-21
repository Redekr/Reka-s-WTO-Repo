#include "p1_hooks.hpp"
#include "basehit_v2.hpp"
#include "hook_runtime.hpp"

#include <windows.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>

namespace wto {

namespace {

uint64_t parse_hex_u64(const nlohmann::json& v) {
    if (v.is_number_unsigned()) return v.get<uint64_t>();
    if (v.is_number_integer() && v.get<int64_t>() >= 0) return static_cast<uint64_t>(v.get<int64_t>());
    const auto text = v.get<std::string>();
    size_t parsed = 0;
    const auto value = std::stoull(text, &parsed, 0);
    if (parsed != text.size() || text.empty() || text[0] < '0' || text[0] > '9') {
        throw std::invalid_argument("Invalid unsigned layout value: " + text);
    }
    return value;
}

bool env_flag_enabled(const wchar_t* name) {
    wchar_t buf[32]{};
    DWORD n = GetEnvironmentVariableW(name, buf, 32);
    if (n == 0) return false;
    return wcscmp(buf, L"1") == 0 || _wcsicmp(buf, L"true") == 0 || _wcsicmp(buf, L"yes") == 0;
}

bool parse_exact_bytes(const std::string& hex, std::vector<uint8_t>& out, std::string& err) {
    out.clear();
    std::string compact;
    for (char c : hex) {
        if (c != ' ' && c != '\t' && c != '\r' && c != '\n') compact.push_back(c);
    }
    if (compact.empty() || (compact.size() % 2) != 0) {
        err = "Invalid replacement hex length";
        return false;
    }
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    out.reserve(compact.size() / 2);
    for (size_t i = 0; i < compact.size(); i += 2) {
        int hi = nib(compact[i]);
        int lo = nib(compact[i + 1]);
        if (hi < 0 || lo < 0) {
            err = "Invalid hex digit in replacement";
            return false;
        }
        out.push_back(static_cast<uint8_t>((hi << 4) | lo));
    }
    return true;
}

enum class RegId : uint8_t {
    None = 0,
    Rax, Rbx, Rcx, Rdx, Rsi, Rdi, Rbp, R8, R9, R10, R11, R12, R13, R14, R15,
};

RegId parse_reg_id(const std::string& name) {
    if (name == "rax") return RegId::Rax;
    if (name == "rbx") return RegId::Rbx;
    if (name == "rcx") return RegId::Rcx;
    if (name == "rdx") return RegId::Rdx;
    if (name == "rsi") return RegId::Rsi;
    if (name == "rdi") return RegId::Rdi;
    if (name == "rbp") return RegId::Rbp;
    if (name == "r8") return RegId::R8;
    if (name == "r9") return RegId::R9;
    if (name == "r10") return RegId::R10;
    if (name == "r11") return RegId::R11;
    if (name == "r12") return RegId::R12;
    if (name == "r13") return RegId::R13;
    if (name == "r14") return RegId::R14;
    if (name == "r15") return RegId::R15;
    return RegId::None;
}

uintptr_t read_ctx_reg(const SafetyHookContext& ctx, RegId reg) {
    switch (reg) {
        case RegId::Rax: return ctx.rax;
        case RegId::Rbx: return ctx.rbx;
        case RegId::Rcx: return ctx.rcx;
        case RegId::Rdx: return ctx.rdx;
        case RegId::Rsi: return ctx.rsi;
        case RegId::Rdi: return ctx.rdi;
        case RegId::Rbp: return ctx.rbp;
        case RegId::R8:  return ctx.r8;
        case RegId::R9:  return ctx.r9;
        case RegId::R10: return ctx.r10;
        case RegId::R11: return ctx.r11;
        case RegId::R12: return ctx.r12;
        case RegId::R13: return ctx.r13;
        case RegId::R14: return ctx.r14;
        case RegId::R15: return ctx.r15;
        default: return 0;
    }
}

bool write_ctx_reg_u8(SafetyHookContext& ctx, RegId reg, uint8_t value) {
    auto set_lo = [value](uintptr_t& slot) {
        slot = (slot & ~static_cast<uintptr_t>(0xFFu)) | static_cast<uintptr_t>(value);
    };
    switch (reg) {
        case RegId::Rax: set_lo(ctx.rax); return true;
        case RegId::Rbx: set_lo(ctx.rbx); return true;
        case RegId::Rcx: set_lo(ctx.rcx); return true;
        case RegId::Rdx: set_lo(ctx.rdx); return true;
        case RegId::Rsi: set_lo(ctx.rsi); return true;
        case RegId::Rdi: set_lo(ctx.rdi); return true;
        case RegId::Rbp: set_lo(ctx.rbp); return true;
        case RegId::R8:  set_lo(ctx.r8);  return true;
        case RegId::R9:  set_lo(ctx.r9);  return true;
        case RegId::R10: set_lo(ctx.r10); return true;
        case RegId::R11: set_lo(ctx.r11); return true;
        case RegId::R12: set_lo(ctx.r12); return true;
        case RegId::R13: set_lo(ctx.r13); return true;
        case RegId::R14: set_lo(ctx.r14); return true;
        case RegId::R15: set_lo(ctx.r15); return true;
        default: return false;
    }
}

bool read_required_offset(const nlohmann::json& obj, const char* key, int64_t& out, std::string& err) {
    if (!obj.contains(key) || obj[key].is_null()) {
        err = std::string("Missing required auto-derived offset: ") + key;
        return false;
    }
    try {
        int64_t val = static_cast<int64_t>(parse_hex_u64(obj[key]));
        if (val < 0) {
            err = std::string("Negative offset for ") + key;
            return false;
        }
        out = val;
        return true;
    } catch (const std::exception& ex) {
        err = std::string("Invalid offset for ") + key + ": " + ex.what();
        return false;
    }
}

bool read_required_reg(const nlohmann::json& obj, const char* key, RegId& out, std::string& err) {
    if (!obj.contains(key) || !obj[key].is_string()) {
        err = std::string("Missing required auto-derived register: ") + key;
        return false;
    }
    RegId r = parse_reg_id(obj[key].get<std::string>());
    if (r == RegId::None) {
        err = std::string("Unsupported register for ") + key + ": " + obj[key].get<std::string>();
        return false;
    }
    out = r;
    return true;
}

bool read_offset_or_shared(
    const nlohmann::json& obj,
    const char* key,
    int64_t shared_val,
    int64_t& out,
    std::string& err
) {
    if (obj.contains(key) && !obj[key].is_null()) {
        return read_required_offset(obj, key, out, err);
    }
    if (shared_val >= 0) {
        out = shared_val;
        return true;
    }
    err = std::string("Missing required auto-derived offset (module & shared): ") + key;
    return false;
}

// ---------------------------------------------------------------------------
// Shared auto-resolved engine globals & .das safe bridge lookup tables
// ---------------------------------------------------------------------------
struct DagorJsonValue {
    uint64_t words[3]{0, 0, 0}; // Native Json::Value (24 bytes; words[1]==3 for double)
};
using EventBusSendFn = void(__fastcall*)(const char* name, const DagorJsonValue* payload, void* unused, bool immediate);
using JsonValueDtorFn = void(__fastcall*)(DagorJsonValue* value);

const volatile uint8_t* g_game_mode_avail = nullptr;
const volatile uint32_t* g_game_mode = nullptr;
const volatile uintptr_t* g_net_session = nullptr;
const volatile uintptr_t* g_world_ptr = nullptr;
const volatile uintptr_t* g_hud_ptr = nullptr;
EventBusSendFn g_eventbus_send = nullptr;
JsonValueDtorFn g_json_dtor = nullptr;

// All struct offsets initialize to -1 (invalid) and MUST be populated from auto-resolved symbols JSON.
int64_t g_world_to_econ_off = -1;
int64_t g_econ_to_state_off = -1;
int64_t g_econ_to_raw_off = -1;
int64_t g_hud_mission_result_delay_off = -1;
int64_t g_offender_eid_off = -1;
int64_t g_offender_flags_off = -1;
uint8_t g_offender_flags_mask = 0;
int64_t g_offender_army_off = -1;

int32_t g_enum_dr_landcrash = -1;
int32_t g_enum_dr_aircrash = -1;
int32_t g_enum_id_mpstatscreen = -1;
int32_t g_enum_id_ab9 = -1;

std::mutex g_layout_mu;
std::unordered_map<std::string, int64_t> g_unit_offsets;
std::unordered_map<std::string, uint64_t> g_vtable_rvas;
std::unordered_map<std::string, uint64_t> g_ammo_pool_rvas;
std::unordered_map<std::string, uint64_t> g_ballistics_rvas;
std::unordered_map<std::string, int64_t> g_enum_values;
std::unordered_map<std::string, uint64_t> g_global_rvas;
std::unordered_map<std::string, int64_t> g_global_offsets;

std::wstring utf8_to_wide_local(const std::string& s) {
    if (s.empty()) return {};
    int len = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (len <= 0) return {};
    std::wstring out(static_cast<size_t>(len), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), len);
    return out;
}

std::string escape_blk_string(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (char c : s) {
        if (c == '\\' || c == '"') {
            out.push_back('\\');
            out.push_back(c);
        } else if (c != '\r' && c != '\n') {
            out.push_back(c);
        }
    }
    return out;
}

struct LivePeInfo {
    uint32_t e_lfanew = 0;
    uint32_t time_date_stamp = 0;
    uint32_t size_of_image = 0;
    uint32_t rdata_start_rva = 0;
    uint32_t rdata_end_rva = 0;
    bool valid = false;
};

LivePeInfo inspect_live_pe(uintptr_t image_base) {
    LivePeInfo info;
    if (image_base == 0 || (image_base & 0xFFFFu) != 0) return info;
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(image_base);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return info;
    if (dos->e_lfanew < 0x40 || dos->e_lfanew > 0x1000) return info;
    const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(image_base + static_cast<uintptr_t>(dos->e_lfanew));
    if (nt->Signature != IMAGE_NT_SIGNATURE) return info;

    info.e_lfanew = static_cast<uint32_t>(dos->e_lfanew);
    info.time_date_stamp = nt->FileHeader.TimeDateStamp;
    info.size_of_image = nt->OptionalHeader.SizeOfImage;
    info.valid = true;

    const auto* sec = IMAGE_FIRST_SECTION(nt);
    for (WORD i = 0; i < nt->FileHeader.NumberOfSections; ++i) {
        if (std::memcmp(sec[i].Name, ".rdata", 6) == 0 && (sec[i].Name[6] == '\0')) {
            const uint32_t span = std::max(sec[i].Misc.VirtualSize, sec[i].SizeOfRawData);
            info.rdata_start_rva = sec[i].VirtualAddress;
            info.rdata_end_rva = sec[i].VirtualAddress + span;
            break;
        }
    }
    return info;
}

bool is_offline_gm_builder() {
    return g_game_mode_avail && *g_game_mode_avail != 0 &&
           g_game_mode && *g_game_mode == 5 &&
           g_net_session && *g_net_session == 0;
}

bool is_offline_no_net() {
    return g_game_mode_avail && *g_game_mode_avail != 0 &&
           g_net_session && *g_net_session == 0;
}

void send_eventbus_null(const char* name) {
    if (!g_eventbus_send || !g_json_dtor || !name) return;
    DagorJsonValue null_json{};
    g_eventbus_send(name, &null_json, nullptr, true);
    g_json_dtor(&null_json);
}

// ---------------------------------------------------------------------------
// 1. p1_net_session_and_death_guard: MidHook on death_guard_0 & death_guard_1
// ---------------------------------------------------------------------------
safetyhook::MidHook g_dg0_hook;
safetyhook::MidHook g_dg1_hook;
uintptr_t g_dg0_cleanup_va = 0;
uintptr_t g_dg1_cleanup_va = 0;
std::atomic<uint64_t> g_dg_hits{0};

void mid_death_guard_0(SafetyHookContext& ctx) {
    if (g_dg0_cleanup_va != 0 && is_offline_gm_builder()) {
        g_dg_hits.fetch_add(1, std::memory_order_relaxed);
        ctx.rip = g_dg0_cleanup_va;
    }
}

void mid_death_guard_1(SafetyHookContext& ctx) {
    if (g_dg1_cleanup_va != 0 && is_offline_gm_builder()) {
        g_dg_hits.fetch_add(1, std::memory_order_relaxed);
        ctx.rip = g_dg1_cleanup_va;
    }
}

// ---------------------------------------------------------------------------
// 2. p1_air_crash_candidate: MidHook reading dynamic Unit reg & offsets -> eventbus
// ---------------------------------------------------------------------------
safetyhook::MidHook g_air_crash_hook;
RegId g_air_crash_unit_reg = RegId::None;
int64_t g_off_unit_eid = -1;
int64_t g_off_unit_reason_inner = -1;
int64_t g_off_unit_army = -1;
std::atomic<uint64_t> g_air_crash_hits{0};

void mid_air_crash_candidate(SafetyHookContext& ctx) {
    if (!is_offline_gm_builder() || !g_eventbus_send || !g_json_dtor) return;
    if (g_air_crash_unit_reg == RegId::None ||
        g_off_unit_reason_inner < 0 || g_off_unit_army < 0 || g_off_unit_eid < 0 ||
        g_enum_dr_landcrash < 0 || g_enum_dr_aircrash < 0) {
        return;
    }
    const auto* unit = reinterpret_cast<const uint8_t*>(read_ctx_reg(ctx, g_air_crash_unit_reg));
    if (!unit) return;

    const int32_t reason_inner = *reinterpret_cast<const int32_t*>(unit + g_off_unit_reason_inner);
    if (reason_inner != g_enum_dr_landcrash && reason_inner != g_enum_dr_aircrash) return;

    const uint8_t army = *(unit + g_off_unit_army);
    if (army != 1 && army != 2) return;

    const uint32_t eid = *reinterpret_cast<const uint32_t*>(unit + g_off_unit_eid);
    if (eid == 0) return;

    char event_name[40]{};
    std::snprintf(event_name, sizeof(event_name), "WTOFFLINE_AirCrash_%08x", eid);
    send_eventbus_null(event_name);
    g_air_crash_hits.fetch_add(1, std::memory_order_relaxed);
}

// ---------------------------------------------------------------------------
// 3. p1_air_damage_eligibility: 3 MidHooks admitting entity-owned offline damage
// ---------------------------------------------------------------------------
struct SevereGateConfig {
    safetyhook::MidHook hook;
    uintptr_t pass_va = 0;
    const volatile uint8_t* flag_ptr = nullptr;
    RegId offender_reg = RegId::None;
    int64_t offender_eid_off = -1;
    int64_t flags_off = -1;
    uint8_t flags_mask = 0;
};
std::array<SevereGateConfig, 3> g_severe_gates;
std::atomic<uint64_t> g_severe_hits{0};

template <size_t Idx>
void mid_severe_gate(SafetyHookContext& ctx) {
    const auto& g = g_severe_gates[Idx];
    if (g.pass_va == 0 || g.offender_reg == RegId::None || g.offender_eid_off < 0) return;
    if (g.flag_ptr != nullptr) {
        if (*g.flag_ptr != 0) return; // Native gate already passes
    } else {
        if (g.flags_off < 0 || g.flags_mask == 0) return;
        const auto* offender = reinterpret_cast<const uint8_t*>(read_ctx_reg(ctx, g.offender_reg));
        if (offender && ((*(offender + g.flags_off) & g.flags_mask) != 0)) return; // Native gate already passes
    }
    if (!is_offline_gm_builder()) return;
    const auto* offender = reinterpret_cast<const uint8_t*>(read_ctx_reg(ctx, g.offender_reg));
    if (!offender) return;
    if (*reinterpret_cast<const uint32_t*>(offender + g.offender_eid_off) == 0) return;
    g_severe_hits.fetch_add(1, std::memory_order_relaxed);
    ctx.rip = g.pass_va;
}

// ---------------------------------------------------------------------------
// 4. p1_stats_and_nuclear_shortcuts: ID_MPSTATSCREEN + ID_ACTION_BAR_ITEM_9
// ---------------------------------------------------------------------------
using GenericCall4Fn = uintptr_t(__fastcall*)(uintptr_t, uintptr_t, uintptr_t, uintptr_t);
safetyhook::MidHook g_stats_call_hook;
safetyhook::MidHook g_nuclear_shortcut_hook;
GenericCall4Fn g_flight_menu_stat_fn = nullptr;
uintptr_t g_stats_after_call_va = 0;
RegId g_stats_action_reg = RegId::None;
RegId g_nuclear_slot_reg = RegId::None;
uint32_t g_stats_action_id = 0;
uint32_t g_nuclear_slot_index = 0;
std::atomic<uint64_t> g_stats_shortcut_hits{0};

void mid_stats_dispatch(SafetyHookContext& ctx) {
    if (g_stats_action_reg == RegId::None || !g_flight_menu_stat_fn || g_stats_after_call_va == 0) return;
    if (static_cast<uint32_t>(read_ctx_reg(ctx, g_stats_action_reg)) == g_stats_action_id) {
        g_stats_shortcut_hits.fetch_add(1, std::memory_order_relaxed);
        ctx.rax = g_flight_menu_stat_fn(ctx.rcx, ctx.rdx, ctx.r8, ctx.r9);
        ctx.rip = g_stats_after_call_va;
    }
}

void mid_nuclear_shortcut(SafetyHookContext& ctx) {
    if (g_nuclear_slot_reg == RegId::None) return;
    if (static_cast<uint32_t>(read_ctx_reg(ctx, g_nuclear_slot_reg)) == g_nuclear_slot_index && is_offline_gm_builder()) {
        send_eventbus_null("WTOFFLINE.nuclearShortcut");
        g_stats_shortcut_hits.fetch_add(1, std::memory_order_relaxed);
    }
}

// ---------------------------------------------------------------------------
// 5. p1_nuclear_detonation: entry InlineHook (ABI args -> TLS) + gate + observer
//    Zero stack-offset reads, zero fixed registers, zero hardcoded struct offsets.
// ---------------------------------------------------------------------------
struct NuclearCallContext {
    const uint8_t* origin = nullptr;
    uint8_t bomb_flags = 0;
    bool active = false;
};
thread_local NuclearCallContext g_tls_nuclear_ctx{};

struct NuclearCallGuard {
    NuclearCallContext prev;
    NuclearCallGuard(const uint8_t* origin, uint8_t bomb_flags) : prev(g_tls_nuclear_ctx) {
        g_tls_nuclear_ctx.origin = origin;
        g_tls_nuclear_ctx.bomb_flags = bomb_flags;
        g_tls_nuclear_ctx.active = true;
    }
    ~NuclearCallGuard() {
        g_tls_nuclear_ctx = prev;
    }
};

safetyhook::InlineHook g_nuke_entry_hook;
safetyhook::MidHook g_nuke_gate_hook;
safetyhook::MidHook g_nuke_obs_hook;
uint32_t g_nuke_origin_arg_idx = 9;
uint32_t g_nuke_flags_arg_idx = 9;
RegId g_nuke_flag_reg = RegId::None;
RegId g_nuke_seq_obj_reg = RegId::None;
int64_t g_nuke_seq_off = -1;
int64_t g_nuke_hud_delay_off = -1;
int64_t g_nuke_offender_eid_off = -1;
int64_t g_nuke_offender_army_off = -1;
std::atomic<uint64_t> g_nuke_hits{0};

uintptr_t __fastcall detour_nuclear_bomb_entry(
    uintptr_t a1,
    uintptr_t a2,
    uintptr_t a3,
    uintptr_t a4,
    uintptr_t a5,
    uintptr_t a6,
    uintptr_t a7,
    uintptr_t a8,
    uintptr_t a9
) {
    const uintptr_t args[9] = {a1, a2, a3, a4, a5, a6, a7, a8, a9};
    const uint8_t* origin = (g_nuke_origin_arg_idx < 9)
        ? reinterpret_cast<const uint8_t*>(args[g_nuke_origin_arg_idx])
        : nullptr;
    const uint8_t bomb_flags = (g_nuke_flags_arg_idx < 9)
        ? static_cast<uint8_t>(args[g_nuke_flags_arg_idx] & 0xFFu)
        : 0u;
    NuclearCallGuard guard(origin, bomb_flags);
    return g_nuke_entry_hook.call<uintptr_t>(a1, a2, a3, a4, a5, a6, a7, a8, a9);
}

void mid_nuclear_gate(SafetyHookContext& ctx) {
    if (g_nuke_flag_reg == RegId::None || g_nuke_seq_obj_reg == RegId::None || g_nuke_seq_off < 0) return;
    if ((read_ctx_reg(ctx, g_nuke_flag_reg) & 0xFFu) != 0) return; // Native debug_nuke already enabled
    if (!is_offline_gm_builder() || !g_tls_nuclear_ctx.active) return;
    if ((g_tls_nuclear_ctx.bomb_flags & 1u) == 0) return;
    const uintptr_t seq_obj = read_ctx_reg(ctx, g_nuke_seq_obj_reg);
    if (seq_obj == 0) return;
    const uint8_t seq_active = *reinterpret_cast<const uint8_t*>(seq_obj + g_nuke_seq_off);
    if (seq_active != 0) return;
    if (write_ctx_reg_u8(ctx, g_nuke_flag_reg, 1u)) {
        g_nuke_hits.fetch_add(1, std::memory_order_relaxed);
    }
}

void mid_nuclear_observer(SafetyHookContext& ctx) {
    (void)ctx;
    if (!is_offline_gm_builder() || !g_tls_nuclear_ctx.active) return;
    if ((g_tls_nuclear_ctx.bomb_flags & 1u) == 0) return;
    const uint8_t* origin = g_tls_nuclear_ctx.origin;
    if (!origin || g_nuke_offender_army_off < 0 || g_nuke_offender_eid_off < 0) return;

    const uint32_t army = *reinterpret_cast<const uint32_t*>(origin + g_nuke_offender_army_off);
    if (army != 1 && army != 2) return;

    if (g_hud_ptr && *g_hud_ptr != 0 && g_nuke_hud_delay_off >= 0) {
        *reinterpret_cast<uint32_t*>(*g_hud_ptr + g_nuke_hud_delay_off) = 0;
    }

    const uint32_t eid = *reinterpret_cast<const uint32_t*>(origin + g_nuke_offender_eid_off);
    if (eid != 0) {
        char owner_evt[48]{};
        std::snprintf(owner_evt, sizeof(owner_evt), "WTOFFLINE_NuclearOwner_%08x", eid);
        send_eventbus_null(owner_evt);
    }
    send_eventbus_null(army == 1 ? "WTOFFLINE_NuclearDetonatedArmy1" : "WTOFFLINE_NuclearDetonatedArmy2");
    g_nuke_hits.fetch_add(1, std::memory_order_relaxed);
}

// ---------------------------------------------------------------------------
// 6. p1_replay_camera: switchSpectatorTargetById AI unit-index selector
// ---------------------------------------------------------------------------
using ReplayUnitSelectorFn = void(__fastcall*)(void* cam, uint32_t unit_idx, uint32_t flag);
safetyhook::InlineHook g_replay_cam_hook;
ReplayUnitSelectorFn g_replay_unit_selector = nullptr;
int64_t g_world_is_replay_off = -1;
int64_t g_world_units_vec_off = -1;
int64_t g_world_units_count_off = -1;
int64_t g_world_cam_off = -1;
int64_t g_cam_is_replay_off = -1;
std::atomic<uint64_t> g_replay_hits{0};

void __fastcall detour_switch_spectator_target_by_id(int32_t target_id) {
    constexpr uint32_t kReplayMagic = 0x40000000u;
    constexpr uint32_t kReplayRange = 0x800u;
    const uint32_t unit_idx = static_cast<uint32_t>(target_id) - kReplayMagic;
    if (unit_idx >= kReplayRange) {
        g_replay_cam_hook.call<void>(target_id);
        return;
    }
    if (!g_world_ptr || !g_replay_unit_selector) return;
    if (g_world_is_replay_off < 0 || g_world_units_vec_off < 0 || g_world_units_count_off < 0 ||
        g_world_cam_off < 0 || g_cam_is_replay_off < 0) {
        return;
    }
    const uintptr_t world = *g_world_ptr;
    if (!world) return;
    if (*reinterpret_cast<const uint8_t*>(world + g_world_is_replay_off) != 1) return;
    const uint32_t unit_count = *reinterpret_cast<const uint32_t*>(world + g_world_units_count_off);
    if (unit_idx >= unit_count) return;
    const uintptr_t unit_vec = *reinterpret_cast<const uintptr_t*>(world + g_world_units_vec_off);
    if (!unit_vec) return;
    if (*reinterpret_cast<const uintptr_t*>(unit_vec + static_cast<size_t>(unit_idx) * sizeof(uintptr_t)) == 0) return;
    const uintptr_t cam = *reinterpret_cast<const uintptr_t*>(world + g_world_cam_off);
    if (!cam) return;
    if (*reinterpret_cast<const uint8_t*>(cam + g_cam_is_replay_off) != 1) return;

    g_replay_hits.fetch_add(1, std::memory_order_relaxed);
    g_replay_unit_selector(reinterpret_cast<void*>(cam), unit_idx, 1u);
}

// ---------------------------------------------------------------------------
// 7. p1_protection_analysis: hangar click admission branch
// ---------------------------------------------------------------------------
safetyhook::MidHook g_pa_hook;
RegId g_pa_base_reg = RegId::None;
int64_t g_pa_field_off = -1;
uint8_t g_pa_expected_val = 1;
uintptr_t g_pa_pass_va = 0;
std::atomic<uint64_t> g_pa_hits{0};

void mid_protection_analysis(SafetyHookContext& ctx) {
    if (g_pa_pass_va == 0 || g_pa_field_off < 0 || g_pa_base_reg == RegId::None) return;
    const uintptr_t obj = read_ctx_reg(ctx, g_pa_base_reg);
    if (obj == 0) return;
    if (*reinterpret_cast<const uint8_t*>(obj + g_pa_field_off) == g_pa_expected_val) return;
    if (!is_offline_no_net()) return;
    g_pa_hits.fetch_add(1, std::memory_order_relaxed);
    ctx.rip = g_pa_pass_va;
}

// ---------------------------------------------------------------------------
// 8. p1_bombing_credit: ABI-clean entry InlineHook on bombing damage function
//    Zero internal register assumptions (no ctx.rsi/rdi/xmm6) & auto-derived offsets.
// ---------------------------------------------------------------------------
safetyhook::InlineHook g_bomb_credit_hook;
int64_t g_bomb_hp_off = -1;
int64_t g_bomb_max_hp_off = -1;
int64_t g_bomb_team_off = -1;
int64_t g_bomb_offender_eid_off = -1;
int64_t g_bomb_offender_army_off = -1;
std::atomic<uint64_t> g_bomb_hits{0};

void __fastcall detour_bombing_credit(void* zone_ptr, const void* offender_ptr, float damage, float extra) {
    const auto* zone = reinterpret_cast<const uint8_t*>(zone_ptr);
    const auto* offender = reinterpret_cast<const uint8_t*>(offender_ptr);
    const float old_hp = (zone && g_bomb_hp_off >= 0)
        ? *reinterpret_cast<const float*>(zone + g_bomb_hp_off)
        : 0.0f;

    g_bomb_credit_hook.call<void>(zone_ptr, offender_ptr, damage, extra);

    if (!zone || !offender || !is_offline_gm_builder()) return;
    if (g_bomb_hp_off < 0 || g_bomb_max_hp_off < 0 || g_bomb_team_off < 0 ||
        g_bomb_offender_eid_off < 0 || g_bomb_offender_army_off < 0) {
        return;
    }

    const uint8_t zone_team = *(zone + g_bomb_team_off);
    if (zone_team != 1 && zone_team != 2) return;
    const uint32_t offender_army = *reinterpret_cast<const uint32_t*>(offender + g_bomb_offender_army_off);
    if (offender_army != (3u - static_cast<uint32_t>(zone_team))) return;
    const uint32_t eid = *reinterpret_cast<const uint32_t*>(offender + g_bomb_offender_eid_off);
    if (eid == 0) return;

    const float cur_hp = *reinterpret_cast<const float*>(zone + g_bomb_hp_off);
    const float max_hp = *reinterpret_cast<const float*>(zone + g_bomb_max_hp_off);
    const float delta = old_hp - cur_hp;
    if (!(delta > 0.0f) || !(max_hp > 0.0f)) return;

    double frac = static_cast<double>(delta) / static_cast<double>(max_hp);
    if (cur_hp <= 0.0f) frac = -frac;

    if (!g_eventbus_send || !g_json_dtor || !basehit_v2::publish(eid, frac, send_eventbus_null)) return;
    g_bomb_hits.fetch_add(1, std::memory_order_relaxed);
}

// ---------------------------------------------------------------------------
// 9. p1_script_bridges_and_hud: blkGetters registrar bridge (attachables blk)
// ---------------------------------------------------------------------------
safetyhook::InlineHook g_blk_reg_hook;
int64_t g_local_attachables_off = -1;
std::atomic<uint64_t> g_script_bridge_hits{0};

void* __fastcall local_attachables_profile_blk_getter() {
    if (!g_world_ptr || g_world_to_econ_off < 0 || g_econ_to_state_off < 0 || g_local_attachables_off < 0) {
        return nullptr;
    }
    const uintptr_t world = *g_world_ptr;
    if (!world) return nullptr;
    const uintptr_t econ_container = *reinterpret_cast<const uintptr_t*>(world + g_world_to_econ_off);
    if (!econ_container) return nullptr;
    const uintptr_t econ_state = *reinterpret_cast<const uintptr_t*>(econ_container + g_econ_to_state_off);
    if (!econ_state) return nullptr;
    return reinterpret_cast<void*>(econ_state + g_local_attachables_off);
}

void* __fastcall detour_blk_getters_registrar(
    void* vm,
    const char* name,
    void* fn,
    void* wrapper,
    uint64_t a5,
    uint64_t a6,
    uint64_t a7
) {
    void* res = g_blk_reg_hook.call<void*>(vm, name, fn, wrapper, a5, a6, a7);
    if (name && std::strcmp(name, "get_raw_profile_blk") == 0) {
        g_script_bridge_hits.fetch_add(1, std::memory_order_relaxed);
        g_blk_reg_hook.call<void*>(
            vm,
            "get_local_attachables_profile_blk",
            reinterpret_cast<void*>(&local_attachables_profile_blk_getter),
            wrapper,
            a5,
            a6,
            a7
        );
    }
    return res;
}

// ---------------------------------------------------------------------------
// 10. p1_respawn_map_selection: selectRespawnBase online gate + 2 painter gates
// ---------------------------------------------------------------------------
safetyhook::MidHook g_respawn_sel_gate_hook;
uintptr_t g_respawn_sel_pass_va = 0;
std::array<safetyhook::MidHook, 2> g_respawn_painter_hooks;
std::array<uintptr_t, 2> g_respawn_painter_pass_va{0, 0};
std::atomic<uint64_t> g_respawn_map_sel_hits{0};

void mid_respawn_select_gate(SafetyHookContext& ctx) {
    if (g_respawn_sel_pass_va != 0 && is_offline_gm_builder()) {
        g_respawn_map_sel_hits.fetch_add(1, std::memory_order_relaxed);
        ctx.rip = g_respawn_sel_pass_va;
    }
}

template <size_t Idx>
void mid_respawn_painter_gate(SafetyHookContext& ctx) {
    const uintptr_t pass_va = g_respawn_painter_pass_va[Idx];
    if (pass_va != 0 && is_offline_gm_builder()) {
        g_respawn_map_sel_hits.fetch_add(1, std::memory_order_relaxed);
        ctx.rip = pass_va;
    }
}

} // namespace

static std::optional<bool> install_p1_module(
    HookManager& mgr,
    uintptr_t image_base,
    const nlohmann::json& mod_entry,
    ModuleStatus& status
) {
    const std::string id = mod_entry.value("id", "");
    std::string err;

    // Layout metadata ingestion (populates shared globals and .das bridge lookup tables)
    if (id == "core_engine_globals") {
        uint64_t gm_avail_rva = parse_hex_u64(mod_entry.at("gameModeAvailGlobalRva"));
        uint64_t gm_rva = parse_hex_u64(mod_entry.at("gameModeGlobalRva"));
        uint64_t eb_rva = parse_hex_u64(mod_entry.at("eventbusSendRva"));
        uint64_t jd_rva = parse_hex_u64(mod_entry.at("jsonValueDtorRva"));
        g_game_mode_avail = reinterpret_cast<const volatile uint8_t*>(image_base + gm_avail_rva);
        g_game_mode = reinterpret_cast<const volatile uint32_t*>(image_base + gm_rva);
        g_eventbus_send = reinterpret_cast<EventBusSendFn>(image_base + eb_rva);
        g_json_dtor = reinterpret_cast<JsonValueDtorFn>(image_base + jd_rva);
        {
            std::scoped_lock lk(g_layout_mu);
            g_global_rvas["gameModeAvailGlobalRva"] = gm_avail_rva;
            g_global_rvas["gameModeGlobalRva"] = gm_rva;
            g_global_rvas["eventbusSendRva"] = eb_rva;
            g_global_rvas["jsonValueDtorRva"] = jd_rva;
            if (mod_entry.contains("getGameModeRva") && !mod_entry["getGameModeRva"].is_null()) {
                g_global_rvas["getGameModeRva"] = parse_hex_u64(mod_entry["getGameModeRva"]);
            }
            if (mod_entry.contains("worldGlobalRva") && !mod_entry["worldGlobalRva"].is_null()) {
                uint64_t w_rva = parse_hex_u64(mod_entry["worldGlobalRva"]);
                g_world_ptr = reinterpret_cast<const volatile uintptr_t*>(image_base + w_rva);
                g_global_rvas["worldGlobalRva"] = w_rva;
            }
            if (mod_entry.contains("hudGlobalRva") && !mod_entry["hudGlobalRva"].is_null()) {
                uint64_t h_rva = parse_hex_u64(mod_entry["hudGlobalRva"]);
                g_hud_ptr = reinterpret_cast<const volatile uintptr_t*>(image_base + h_rva);
                g_global_rvas["hudGlobalRva"] = h_rva;
            }
            if (mod_entry.contains("worldToEconContainerOffset") && !mod_entry["worldToEconContainerOffset"].is_null()) {
                g_world_to_econ_off = static_cast<int64_t>(parse_hex_u64(mod_entry["worldToEconContainerOffset"]));
                g_global_offsets["worldToEconContainerOffset"] = g_world_to_econ_off;
            }
            if (mod_entry.contains("econContainerToStateOffset") && !mod_entry["econContainerToStateOffset"].is_null()) {
                g_econ_to_state_off = static_cast<int64_t>(parse_hex_u64(mod_entry["econContainerToStateOffset"]));
                g_global_offsets["econContainerToStateOffset"] = g_econ_to_state_off;
            }
            if (mod_entry.contains("econStateToRawProfileOffset") && !mod_entry["econStateToRawProfileOffset"].is_null()) {
                g_econ_to_raw_off = static_cast<int64_t>(parse_hex_u64(mod_entry["econStateToRawProfileOffset"]));
                g_global_offsets["econStateToRawProfileOffset"] = g_econ_to_raw_off;
            }
            if (mod_entry.contains("hudMissionResultDelayOffset") && !mod_entry["hudMissionResultDelayOffset"].is_null()) {
                g_hud_mission_result_delay_off = static_cast<int64_t>(parse_hex_u64(mod_entry["hudMissionResultDelayOffset"]));
                g_global_offsets["hudMissionResultDelayOffset"] = g_hud_mission_result_delay_off;
            }
        }
        status.state = "installed";
        status.detail = "Loaded core engine globals (game_mode/eventbus/World/HUD)";
        return true;
    }

    if (id == "unit_layout_and_enums") {
        std::scoped_lock lk(g_layout_mu);
        if (mod_entry.contains("enums") && mod_entry["enums"].is_object()) {
            const auto& e = mod_entry["enums"];
            for (auto it = e.begin(); it != e.end(); ++it) {
                if (it.value().is_number_integer()) {
                    g_enum_values[it.key()] = it.value().get<int64_t>();
                }
            }
            if (e.contains("DR_LANDCRASH")) g_enum_dr_landcrash = e["DR_LANDCRASH"].get<int32_t>();
            if (e.contains("DR_AIRCRASH")) g_enum_dr_aircrash = e["DR_AIRCRASH"].get<int32_t>();
            if (e.contains("ID_MPSTATSCREEN")) g_enum_id_mpstatscreen = e["ID_MPSTATSCREEN"].get<int32_t>();
            if (e.contains("ID_ACTION_BAR_ITEM_9")) g_enum_id_ab9 = e["ID_ACTION_BAR_ITEM_9"].get<int32_t>();
        }
        if (mod_entry.contains("unitEidOffset") && !mod_entry["unitEidOffset"].is_null()) {
            g_off_unit_eid = static_cast<int64_t>(parse_hex_u64(mod_entry["unitEidOffset"]));
            g_unit_offsets["getEid"] = g_off_unit_eid;
        }
        if (mod_entry.contains("unitIsAliveOffset") && !mod_entry["unitIsAliveOffset"].is_null()) {
            g_unit_offsets["isAlive"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitIsAliveOffset"]));
        }
        if (mod_entry.contains("unitPhysicsFlagsOffset") && !mod_entry["unitPhysicsFlagsOffset"].is_null()) {
            g_unit_offsets["physicsFlags"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitPhysicsFlagsOffset"]));
        }
        if (mod_entry.contains("unitVtablePhysicsSlot") && !mod_entry["unitVtablePhysicsSlot"].is_null()) {
            g_unit_offsets["vtablePhysicsSlot"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitVtablePhysicsSlot"]));
        }
        if (mod_entry.contains("unitMagic4efffeabOffset") && !mod_entry["unitMagic4efffeabOffset"].is_null()) {
            g_unit_offsets["magic4efffeab"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitMagic4efffeabOffset"]));
        }
        status.state = "installed";
        status.detail = "Loaded Unit layout & enum constants";
        return true;
    }

    if (id == "das_vtables_and_ammo_pools") {
        std::scoped_lock lk(g_layout_mu);
        if (mod_entry.contains("vtables") && mod_entry["vtables"].is_object()) {
            for (auto it = mod_entry["vtables"].begin(); it != mod_entry["vtables"].end(); ++it) {
                g_vtable_rvas[it.key()] = parse_hex_u64(it.value());
            }
        }
        if (mod_entry.contains("groundPartDamageFnRva") && !mod_entry["groundPartDamageFnRva"].is_null()) {
            uint64_t fn_rva = parse_hex_u64(mod_entry["groundPartDamageFnRva"]);
            g_vtable_rvas["groundPartDamageFn"] = fn_rva;
            g_global_rvas["groundPartDamageFnRva"] = fn_rva;
        }
        if (mod_entry.contains("groundPartDamageSlotOffset") && !mod_entry["groundPartDamageSlotOffset"].is_null()) {
            g_global_offsets["groundPartDamageSlotOffset"] = static_cast<int64_t>(parse_hex_u64(mod_entry["groundPartDamageSlotOffset"]));
        }
        if (mod_entry.contains("groundVtableCount") && mod_entry["groundVtableCount"].is_number_integer()) {
            g_global_offsets["groundVtableCount"] = mod_entry["groundVtableCount"].get<int64_t>();
        }
        if (mod_entry.contains("ammoPools") && mod_entry["ammoPools"].is_object()) {
            const auto& pools = mod_entry["ammoPools"];
            for (auto it = pools.begin(); it != pools.end(); ++it) {
                g_ammo_pool_rvas[it.key()] = parse_hex_u64(it.value());
            }
            if (pools.contains("shellAmmoNameMapRva")) {
                g_ammo_pool_rvas["shell"] = parse_hex_u64(pools["shellAmmoNameMapRva"]);
            }
            if (pools.contains("gunAmmoNameMapRva")) {
                g_ammo_pool_rvas["gun"] = parse_hex_u64(pools["gunAmmoNameMapRva"]);
            }
        }
        if (mod_entry.contains("ammoMapOffsets") && mod_entry["ammoMapOffsets"].is_object()) {
            for (auto it = mod_entry["ammoMapOffsets"].begin(); it != mod_entry["ammoMapOffsets"].end(); ++it) {
                if (!it.value().is_null()) {
                    g_global_offsets[it.key()] = static_cast<int64_t>(parse_hex_u64(it.value()));
                }
            }
        }
        status.state = "installed";
        status.detail = "Loaded .das vtables & ammo NameMap pools";
        return true;
    }

    if (id == "das_ballistics_and_offsets") {
        std::scoped_lock lk(g_layout_mu);
        if (mod_entry.contains("ballisticsGlobals") && mod_entry["ballisticsGlobals"].is_object()) {
            const auto& bg = mod_entry["ballisticsGlobals"];
            for (auto it = bg.begin(); it != bg.end(); ++it) {
                uint64_t val = parse_hex_u64(it.value());
                g_ballistics_rvas[it.key()] = val;
                if (it.key().size() > 3 && it.key().substr(it.key().size() - 3) == "Rva") {
                    g_ballistics_rvas[it.key().substr(0, it.key().size() - 3)] = val;
                }
            }
        }
        if (mod_entry.contains("unitOffsets") && mod_entry["unitOffsets"].is_object()) {
            for (auto it = mod_entry["unitOffsets"].begin(); it != mod_entry["unitOffsets"].end(); ++it) {
                if (!it.value().is_null()) {
                    g_unit_offsets[it.key()] = static_cast<int64_t>(parse_hex_u64(it.value()));
                }
            }
        }
        if (g_unit_offsets.count("getEid")) g_off_unit_eid = g_unit_offsets["getEid"];
        if (g_unit_offsets.count("army")) g_off_unit_army = g_unit_offsets["army"];
        if (g_unit_offsets.count("reasonInner")) g_off_unit_reason_inner = g_unit_offsets["reasonInner"];
        status.state = "installed";
        status.detail = "Loaded .das ballistics & unified Unit offset table";
        return true;
    }

    if (id == "das_extended_layouts") {
        std::scoped_lock lk(g_layout_mu);
        if (mod_entry.contains("vtables") && mod_entry["vtables"].is_object()) {
            for (auto it = mod_entry["vtables"].begin(); it != mod_entry["vtables"].end(); ++it) {
                if (!it.value().is_null()) {
                    g_vtable_rvas[it.key()] = parse_hex_u64(it.value());
                }
            }
        }
        if (mod_entry.contains("unitOffsets") && mod_entry["unitOffsets"].is_object()) {
            for (auto it = mod_entry["unitOffsets"].begin(); it != mod_entry["unitOffsets"].end(); ++it) {
                if (!it.value().is_null()) {
                    g_unit_offsets[it.key()] = static_cast<int64_t>(parse_hex_u64(it.value()));
                }
            }
        }
        if (mod_entry.contains("structOffsets") && mod_entry["structOffsets"].is_object()) {
            for (auto it = mod_entry["structOffsets"].begin(); it != mod_entry["structOffsets"].end(); ++it) {
                if (!it.value().is_null()) {
                    g_global_offsets[it.key()] = static_cast<int64_t>(parse_hex_u64(it.value()));
                }
            }
        }
        status.state = "installed";
        status.detail = "Loaded extended .das vtables, Unit offsets, and struct layouts (13/13 coverage)";
        return true;
    }

    // Community user-skin rendering toggle (opt-in via WOP_ENABLE_USER_SKINS=1)
    if (id == "p1_community_user_skins") {
        if (mod_entry.contains("unitPlayerNoOffset") && !mod_entry["unitPlayerNoOffset"].is_null()) {
            std::scoped_lock lk(g_layout_mu);
            g_unit_offsets["playerNo"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitPlayerNoOffset"]));
        }
        if (!env_flag_enabled(L"WOP_ENABLE_USER_SKINS")) {
            status.state = "skipped";
            status.detail = "Disabled by default (set WOP_ENABLE_USER_SKINS=1 to enable in memory)";
            return true;
        }
        for (const auto& site : mod_entry.at("sites")) {
            uint64_t rva = parse_hex_u64(site.at("rva"));
            BytePattern pat;
            std::vector<uint8_t> repl;
            if (!parse_hex_pattern(site.at("fingerprint").get<std::string>(), pat, err) ||
                !parse_exact_bytes(site.at("replacement").get<std::string>(), repl, err) ||
                !mgr.install_verified_patch(image_base + rva, pat, repl, err)) {
                status.detail = err;
                return false;
            }
            status.hook_rvas.push_back(rva);
        }
        status.state = "installed";
        status.detail = "Community user-skin rendering switches enabled in memory";
        return true;
    }

    // 1. P1 Match Death Guard MidHooks
    if (id == "p1_net_session_and_death_guard") {
        uint64_t net_rva = parse_hex_u64(mod_entry.at("netSessionGlobalRva"));
        g_net_session = reinterpret_cast<const volatile uintptr_t*>(image_base + net_rva);
        {
            std::scoped_lock lk(g_layout_mu);
            g_global_rvas["netSessionGlobalRva"] = net_rva;
        }
        const auto& sites = mod_entry.at("sites");
        if (sites.size() < 2) {
            status.detail = "Expected 2 death_guard sites";
            return false;
        }
        for (size_t i = 0; i < 2; ++i) {
            const auto& s = sites[i];
            if (!s.contains("cleanupRva") || s["cleanupRva"].is_null()) {
                if (i == 1) {
                    g_dg0_hook = {};
                    g_dg0_cleanup_va = 0;
                    status.hook_rvas.clear();
                }
                status.detail = "Missing cleanupRva for " + s.value("name", "dg");
                return false;
            }
            uint64_t rva = parse_hex_u64(s.at("rva"));
            uintptr_t cleanup = image_base + parse_hex_u64(s.at("cleanupRva"));
            BytePattern pat;
            if (!parse_hex_pattern(s.at("fingerprint").get<std::string>(), pat, err)) {
                if (i == 1) {
                    g_dg0_hook = {};
                    g_dg0_cleanup_va = 0;
                    status.hook_rvas.clear();
                }
                status.detail = err;
                return false;
            }
            if (i == 0) {
                g_dg0_cleanup_va = cleanup;
                if (!mgr.install_mid_hook(image_base + rva, &mid_death_guard_0, pat, g_dg0_hook, err)) {
                    g_dg0_cleanup_va = 0;
                    status.detail = err;
                    return false;
                }
            } else {
                g_dg1_cleanup_va = cleanup;
                if (!mgr.install_mid_hook(image_base + rva, &mid_death_guard_1, pat, g_dg1_hook, err)) {
                    g_dg1_cleanup_va = 0;
                    g_dg0_hook = {};
                    g_dg0_cleanup_va = 0;
                    status.hook_rvas.clear();
                    status.detail = err;
                    return false;
                }
            }
            status.hook_rvas.push_back(rva);
        }
        status.state = "installed";
        status.detail = "P1 match death guard MidHooks installed";
        return true;
    }

    // 2. P1 Air Crash Candidate Observer MidHook (zero hardcoded reg/offsets)
    if (id == "p1_air_crash_candidate") {
        RegId unit_reg = RegId::None;
        int64_t reason_inner_off = -1;
        int64_t unit_eid_off = -1;
        int64_t unit_army_off = -1;
        if (!read_required_reg(mod_entry, "unitReg", unit_reg, err) ||
            !read_required_offset(mod_entry, "unitReasonInnerOffset", reason_inner_off, err) ||
            !read_offset_or_shared(mod_entry, "unitEidOffset", g_off_unit_eid, unit_eid_off, err) ||
            !read_offset_or_shared(mod_entry, "unitArmyOffset", g_off_unit_army, unit_army_off, err)) {
            status.detail = err;
            return false;
        }
        if (g_enum_dr_landcrash < 0 || g_enum_dr_aircrash < 0) {
            status.detail = "Missing auto-derived DR_LANDCRASH/DR_AIRCRASH enum values";
            return false;
        }
        uint64_t rva = parse_hex_u64(mod_entry.at("rva"));
        BytePattern pat;
        if (!parse_hex_pattern(mod_entry.at("fingerprint").get<std::string>(), pat, err)) {
            status.detail = err;
            return false;
        }
        g_air_crash_unit_reg = unit_reg;
        g_off_unit_reason_inner = reason_inner_off;
        g_off_unit_eid = unit_eid_off;
        g_off_unit_army = unit_army_off;
        {
            std::scoped_lock lk(g_layout_mu);
            g_unit_offsets["reasonInner"] = reason_inner_off;
            g_unit_offsets["getEid"] = unit_eid_off;
            g_unit_offsets["army"] = unit_army_off;
            if (mod_entry.contains("unitDeathDataOffset") && !mod_entry["unitDeathDataOffset"].is_null()) {
                g_unit_offsets["deathData"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitDeathDataOffset"]));
            }
            if (mod_entry.contains("unitDeathOwnerOffset") && !mod_entry["unitDeathOwnerOffset"].is_null()) {
                g_unit_offsets["deathOwner"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitDeathOwnerOffset"]));
            }
        }
        if (!mgr.install_mid_hook(image_base + rva, &mid_air_crash_candidate, pat, g_air_crash_hook, err)) {
            g_air_crash_unit_reg = RegId::None;
            status.detail = err;
            return false;
        }
        status.hook_rvas.push_back(rva);
        status.state = "installed";
        status.detail = "P1 air crash candidate MidHook installed (dynamic unitReg & offsets)";
        return true;
    }

    // 3. P1 Air Severe-Damage Eligibility MidHooks (3 gates; zero hardcoded reg/offsets/masks)
    if (id == "p1_air_damage_eligibility") {
        {
            std::scoped_lock lk(g_layout_mu);
            if (mod_entry.contains("unitArmyOffset") && !mod_entry["unitArmyOffset"].is_null()) {
                g_off_unit_army = static_cast<int64_t>(parse_hex_u64(mod_entry["unitArmyOffset"]));
                g_unit_offsets["army"] = g_off_unit_army;
            }
            if (mod_entry.contains("unitSevereDataOffset") && !mod_entry["unitSevereDataOffset"].is_null()) {
                g_unit_offsets["severeData"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitSevereDataOffset"]));
            }
            if (mod_entry.contains("unitSevereOwnerOffset") && !mod_entry["unitSevereOwnerOffset"].is_null()) {
                g_unit_offsets["severeOwner"] = static_cast<int64_t>(parse_hex_u64(mod_entry["unitSevereOwnerOffset"]));
            }
            if (mod_entry.contains("offenderEidOffset") && !mod_entry["offenderEidOffset"].is_null()) {
                g_offender_eid_off = static_cast<int64_t>(parse_hex_u64(mod_entry["offenderEidOffset"]));
                g_global_offsets["offenderEidOffset"] = g_offender_eid_off;
            }
            if (mod_entry.contains("offenderFlagsOffset") && !mod_entry["offenderFlagsOffset"].is_null()) {
                g_offender_flags_off = static_cast<int64_t>(parse_hex_u64(mod_entry["offenderFlagsOffset"]));
                g_global_offsets["offenderFlagsOffset"] = g_offender_flags_off;
            }
            if (mod_entry.contains("offenderFlagsMask") && !mod_entry["offenderFlagsMask"].is_null()) {
                uint64_t m = parse_hex_u64(mod_entry["offenderFlagsMask"]);
                if (m >= 1 && m <= 0xFFu) {
                    g_offender_flags_mask = static_cast<uint8_t>(m);
                    g_global_offsets["offenderFlagsMask"] = static_cast<int64_t>(g_offender_flags_mask);
                }
            }
            if (mod_entry.contains("offenderArmyOffset") && !mod_entry["offenderArmyOffset"].is_null()) {
                g_offender_army_off = static_cast<int64_t>(parse_hex_u64(mod_entry["offenderArmyOffset"]));
                g_global_offsets["offenderArmyOffset"] = g_offender_army_off;
            }
        }
        const auto& sites = mod_entry.at("sites");
        if (sites.size() < 2 || sites.size() > g_severe_gates.size()) {
            status.detail = "Unexpected severe damage gate count";
            return false;
        }
        constexpr std::array<safetyhook::MidHookFn, 3> kFns = {
            &mid_severe_gate<0>, &mid_severe_gate<1>, &mid_severe_gate<2>
        };
        auto rollback_gates = [&](size_t count) {
            for (size_t k = 0; k < count; ++k) {
                g_severe_gates[k] = SevereGateConfig{};
            }
            status.hook_rvas.clear();
        };
        for (size_t i = 0; i < sites.size(); ++i) {
            const auto& s = sites[i];
            if (s.value("alreadyPatched", false) || !s.contains("passRva") || s["passRva"].is_null()) {
                rollback_gates(i);
                status.detail = "Severe gate missing passRva or pre-patched: " + s.value("name", "gate");
                return false;
            }
            RegId offender_reg = RegId::None;
            int64_t eid_off = -1;
            if (!read_required_reg(s, "offenderReg", offender_reg, err) ||
                !read_offset_or_shared(s, "offenderEidOffset", g_offender_eid_off, eid_off, err)) {
                rollback_gates(i);
                status.detail = s.value("name", "gate") + ": " + err;
                return false;
            }
            const volatile uint8_t* flag_ptr = (s.contains("flagGlobalRva") && !s["flagGlobalRva"].is_null())
                ? reinterpret_cast<const volatile uint8_t*>(image_base + parse_hex_u64(s["flagGlobalRva"]))
                : nullptr;
            int64_t flags_off = -1;
            uint8_t flags_mask = 0;
            if (flag_ptr == nullptr) {
                if (!read_offset_or_shared(s, "flagsOffset", g_offender_flags_off, flags_off, err)) {
                    rollback_gates(i);
                    status.detail = s.value("name", "gate") + ": " + err;
                    return false;
                }
                uint64_t mask_val = 0;
                if (s.contains("flagsMask") && !s["flagsMask"].is_null()) {
                    mask_val = parse_hex_u64(s["flagsMask"]);
                } else {
                    mask_val = g_offender_flags_mask;
                }
                if (mask_val == 0 || mask_val > 0xFFu) {
                    rollback_gates(i);
                    status.detail = s.value("name", "gate") + ": missing or invalid auto-derived flagsMask";
                    return false;
                }
                flags_mask = static_cast<uint8_t>(mask_val);
            }

            uint64_t rva = parse_hex_u64(s.at("rva"));
            g_severe_gates[i].pass_va = image_base + parse_hex_u64(s.at("passRva"));
            g_severe_gates[i].flag_ptr = flag_ptr;
            g_severe_gates[i].offender_reg = offender_reg;
            g_severe_gates[i].offender_eid_off = eid_off;
            g_severe_gates[i].flags_off = flags_off;
            g_severe_gates[i].flags_mask = flags_mask;

            BytePattern pat;
            if (!parse_hex_pattern(s.at("fingerprint").get<std::string>(), pat, err) ||
                !mgr.install_mid_hook(image_base + rva, kFns[i], pat, g_severe_gates[i].hook, err)) {
                rollback_gates(i + 1);
                status.detail = err;
                return false;
            }
            status.hook_rvas.push_back(rva);
        }
        status.state = "installed";
        status.detail = "P1 air severe-damage eligibility (" + std::to_string(sites.size()) + " MidHooks, dynamic reg/offsets) installed";
        return true;
    }

    // 4. P1 Stats Panel (ID_MPSTATSCREEN) & Nuclear Action-Bar Shortcut MidHooks
    if (id == "p1_stats_and_nuclear_shortcuts") {
        if (!mod_entry.contains("statsCallRva") || mod_entry["statsCallRva"].is_null() ||
            !mod_entry.contains("statsCallAfterRva") || mod_entry["statsCallAfterRva"].is_null() ||
            !mod_entry.contains("flightMenuStatFnRva") || mod_entry["flightMenuStatFnRva"].is_null() ||
            !mod_entry.contains("nuclearShortcutCallRva") || mod_entry["nuclearShortcutCallRva"].is_null()) {
            status.detail = "Missing required stats/nuclear shortcut RVA fields";
            return false;
        }
        RegId stats_reg = RegId::None;
        RegId slot_reg = RegId::None;
        if (!read_required_reg(mod_entry, "statsActionReg", stats_reg, err) ||
            !read_required_reg(mod_entry, "nuclearSlotReg", slot_reg, err)) {
            status.detail = err;
            return false;
        }
        int64_t stats_action_id = -1;
        if (mod_entry.contains("statsActionId") && mod_entry["statsActionId"].is_number_integer()) {
            stats_action_id = mod_entry["statsActionId"].get<int64_t>();
        } else if (g_enum_id_mpstatscreen >= 0) {
            stats_action_id = g_enum_id_mpstatscreen;
        }
        if (stats_action_id < 0 || stats_action_id > 0xFFFFFFFFll) {
            status.detail = "Missing auto-derived statsActionId";
            return false;
        }
        if (!mod_entry.contains("nuclearSlotIndex") || !mod_entry["nuclearSlotIndex"].is_number_integer()) {
            status.detail = "Missing auto-derived nuclearSlotIndex";
            return false;
        }
        int64_t slot_idx = mod_entry["nuclearSlotIndex"].get<int64_t>();
        if (slot_idx < 0 || slot_idx > 0xFFFFFFFFll) {
            status.detail = "Invalid nuclearSlotIndex";
            return false;
        }

        uint64_t stats_rva = parse_hex_u64(mod_entry.at("statsCallRva"));
        g_stats_after_call_va = image_base + parse_hex_u64(mod_entry.at("statsCallAfterRva"));
        g_flight_menu_stat_fn = reinterpret_cast<GenericCall4Fn>(image_base + parse_hex_u64(mod_entry.at("flightMenuStatFnRva")));
        g_stats_action_reg = stats_reg;
        g_nuclear_slot_reg = slot_reg;
        g_stats_action_id = static_cast<uint32_t>(stats_action_id);
        g_nuclear_slot_index = static_cast<uint32_t>(slot_idx);

        BytePattern stats_pat;
        if (!parse_hex_pattern(mod_entry.at("statsCallFingerprint").get<std::string>(), stats_pat, err) ||
            !mgr.install_mid_hook(image_base + stats_rva, &mid_stats_dispatch, stats_pat, g_stats_call_hook, err)) {
            g_stats_action_reg = RegId::None;
            g_nuclear_slot_reg = RegId::None;
            status.detail = "statsCall MidHook failed: " + err;
            return false;
        }
        status.hook_rvas.push_back(stats_rva);

        uint64_t ab_rva = parse_hex_u64(mod_entry.at("nuclearShortcutCallRva"));
        BytePattern ab_pat;
        if (!parse_hex_pattern(mod_entry.at("nuclearShortcutFingerprint").get<std::string>(), ab_pat, err) ||
            !mgr.install_mid_hook(image_base + ab_rva, &mid_nuclear_shortcut, ab_pat, g_nuclear_shortcut_hook, err)) {
            g_stats_call_hook = {};
            g_stats_action_reg = RegId::None;
            g_nuclear_slot_reg = RegId::None;
            status.hook_rvas.clear();
            status.detail = "nuclearShortcut MidHook failed: " + err;
            return false;
        }
        status.hook_rvas.push_back(ab_rva);
        status.state = "installed";
        status.detail = "P1 stats panel & nuclear shortcut MidHooks installed (dynamic regs)";
        return true;
    }

    // 5. P1 Nuclear Detonation Entry InlineHook + Gate/Observer MidHooks (ZERO stack-offset reads)
    if (id == "p1_nuclear_detonation") {
        if (mod_entry.value("alreadyPatched", false) ||
            !mod_entry.contains("entryRva") || mod_entry["entryRva"].is_null() ||
            !mod_entry.contains("entryFingerprint") || !mod_entry["entryFingerprint"].is_string() ||
            !mod_entry.contains("originArgIndex") || !mod_entry["originArgIndex"].is_number_integer() ||
            !mod_entry.contains("bombFlagsArgIndex") || !mod_entry["bombFlagsArgIndex"].is_number_integer()) {
            status.detail = "Nuclear detonation ABI entry metadata incomplete or pre-patched";
            return false;
        }
        const int64_t origin_idx = mod_entry["originArgIndex"].get<int64_t>();
        const int64_t flags_idx = mod_entry["bombFlagsArgIndex"].get<int64_t>();
        if (origin_idx < 0 || origin_idx >= 9 || flags_idx < 0 || flags_idx >= 9) {
            status.detail = "Nuclear detonation ABI arg indices out of supported range [0..8]";
            return false;
        }
        RegId flag_reg = RegId::None;
        RegId seq_obj_reg = RegId::None;
        int64_t seq_off = -1;
        int64_t hud_delay_off = -1;
        int64_t offender_eid_off = -1;
        int64_t offender_army_off = -1;
        if (!read_required_reg(mod_entry, "gateFlagReg", flag_reg, err) ||
            !read_required_reg(mod_entry, "gateSeqObjReg", seq_obj_reg, err) ||
            !read_required_offset(mod_entry, "nukeSeqOffset", seq_off, err) ||
            !read_offset_or_shared(mod_entry, "hudMissionResultDelayOffset", g_hud_mission_result_delay_off, hud_delay_off, err) ||
            !read_offset_or_shared(mod_entry, "offenderEidOffset", g_offender_eid_off, offender_eid_off, err) ||
            !read_offset_or_shared(mod_entry, "offenderArmyOffset", g_offender_army_off, offender_army_off, err)) {
            status.detail = err;
            return false;
        }

        uint64_t entry_rva = parse_hex_u64(mod_entry.at("entryRva"));
        uint64_t gate_rva = parse_hex_u64(mod_entry.at("rva"));
        g_nuke_origin_arg_idx = static_cast<uint32_t>(origin_idx);
        g_nuke_flags_arg_idx = static_cast<uint32_t>(flags_idx);
        g_nuke_flag_reg = flag_reg;
        g_nuke_seq_obj_reg = seq_obj_reg;
        g_nuke_seq_off = seq_off;
        g_nuke_hud_delay_off = hud_delay_off;
        g_nuke_offender_eid_off = offender_eid_off;
        g_nuke_offender_army_off = offender_army_off;

        auto rollback_nuke = [&]() {
            g_nuke_obs_hook = {};
            g_nuke_gate_hook = {};
            g_nuke_entry_hook = {};
            g_nuke_origin_arg_idx = 9;
            g_nuke_flags_arg_idx = 9;
            g_nuke_flag_reg = RegId::None;
            g_nuke_seq_obj_reg = RegId::None;
            g_nuke_seq_off = -1;
            g_nuke_hud_delay_off = -1;
            g_nuke_offender_eid_off = -1;
            g_nuke_offender_army_off = -1;
            status.hook_rvas.clear();
        };

        BytePattern entry_pat;
        if (!parse_hex_pattern(mod_entry.at("entryFingerprint").get<std::string>(), entry_pat, err) ||
            !mgr.install_inline_hook(
                image_base + entry_rva,
                reinterpret_cast<void*>(&detour_nuclear_bomb_entry),
                entry_pat,
                g_nuke_entry_hook,
                err
            )) {
            rollback_nuke();
            status.detail = "nuclear entry InlineHook failed: " + err;
            return false;
        }
        status.hook_rvas.push_back(entry_rva);

        BytePattern gate_pat;
        if (!parse_hex_pattern(mod_entry.at("fingerprint").get<std::string>(), gate_pat, err) ||
            !mgr.install_mid_hook(image_base + gate_rva, &mid_nuclear_gate, gate_pat, g_nuke_gate_hook, err)) {
            rollback_nuke();
            status.detail = "nuclear gate MidHook failed: " + err;
            return false;
        }
        status.hook_rvas.push_back(gate_rva);

        if (mod_entry.contains("observerRva") && !mod_entry["observerRva"].is_null()) {
            uint64_t obs_rva = parse_hex_u64(mod_entry.at("observerRva"));
            BytePattern obs_pat;
            if (!parse_hex_pattern(mod_entry.at("observerFingerprint").get<std::string>(), obs_pat, err) ||
                !mgr.install_mid_hook(image_base + obs_rva, &mid_nuclear_observer, obs_pat, g_nuke_obs_hook, err)) {
                rollback_nuke();
                status.detail = "nuclear observer MidHook failed: " + err;
                return false;
            }
            status.hook_rvas.push_back(obs_rva);
        }
        status.state = "installed";
        status.detail = "P1 nuclear detonation entry InlineHook + gate/observer MidHooks installed (zero stack offsets)";
        return true;
    }

    // 6. P1 Replay Camera InlineHook
    if (id == "p1_replay_camera") {
        if (mod_entry.value("alreadyPatched", false) ||
            !mod_entry.contains("nativeUnitSelectorRva") || mod_entry["nativeUnitSelectorRva"].is_null()) {
            status.detail = "Replay camera missing nativeUnitSelectorRva or pre-patched";
            return false;
        }
        int64_t world_is_replay = -1;
        int64_t world_units_vec = -1;
        int64_t world_units_count = -1;
        int64_t world_cam = -1;
        int64_t cam_is_replay = -1;
        if (!read_required_offset(mod_entry, "worldIsReplayOffset", world_is_replay, err) ||
            !read_required_offset(mod_entry, "worldUnitsVecOffset", world_units_vec, err) ||
            !read_required_offset(mod_entry, "worldUnitsCountOffset", world_units_count, err) ||
            !read_required_offset(mod_entry, "worldToCameraOffset", world_cam, err) ||
            !read_required_offset(mod_entry, "camIsReplayOffset", cam_is_replay, err)) {
            status.detail = err;
            return false;
        }
        uint64_t rva = parse_hex_u64(mod_entry.at("rva"));
        g_replay_unit_selector = reinterpret_cast<ReplayUnitSelectorFn>(image_base + parse_hex_u64(mod_entry.at("nativeUnitSelectorRva")));
        g_world_is_replay_off = world_is_replay;
        g_world_units_vec_off = world_units_vec;
        g_world_units_count_off = world_units_count;
        g_world_cam_off = world_cam;
        g_cam_is_replay_off = cam_is_replay;

        BytePattern pat;
        if (!parse_hex_pattern(mod_entry.at("fingerprint").get<std::string>(), pat, err) ||
            !mgr.install_inline_hook(image_base + rva, reinterpret_cast<void*>(&detour_switch_spectator_target_by_id), pat, g_replay_cam_hook, err)) {
            g_replay_unit_selector = nullptr;
            status.detail = err;
            return false;
        }
        status.hook_rvas.push_back(rva);
        status.state = "installed";
        status.detail = "P1 replay camera InlineHook installed";
        return true;
    }

    // 7. P1 Protection Analysis Admission MidHook (dynamic baseReg/offset/value)
    if (id == "p1_protection_analysis") {
        if (mod_entry.value("alreadyPatched", false) ||
            !mod_entry.contains("passRva") || mod_entry["passRva"].is_null()) {
            status.detail = "Protection analysis missing passRva or pre-patched";
            return false;
        }
        RegId base_reg = RegId::None;
        int64_t field_off = -1;
        if (!read_required_reg(mod_entry, "baseReg", base_reg, err) ||
            !read_required_offset(mod_entry, "fieldOffset", field_off, err)) {
            status.detail = err;
            return false;
        }
        if (!mod_entry.contains("expectedValue") || !mod_entry["expectedValue"].is_number_integer()) {
            status.detail = "Missing auto-derived expectedValue for protection analysis";
            return false;
        }
        int64_t exp_val = mod_entry["expectedValue"].get<int64_t>();
        if (exp_val < 0 || exp_val > 0xFF) {
            status.detail = "Invalid expectedValue for protection analysis";
            return false;
        }

        uint64_t rva = parse_hex_u64(mod_entry.at("rva"));
        g_pa_base_reg = base_reg;
        g_pa_field_off = field_off;
        g_pa_expected_val = static_cast<uint8_t>(exp_val);
        g_pa_pass_va = image_base + parse_hex_u64(mod_entry.at("passRva"));

        BytePattern pat;
        if (!parse_hex_pattern(mod_entry.at("fingerprint").get<std::string>(), pat, err) ||
            !mgr.install_mid_hook(image_base + rva, &mid_protection_analysis, pat, g_pa_hook, err)) {
            g_pa_base_reg = RegId::None;
            g_pa_field_off = -1;
            g_pa_pass_va = 0;
            status.detail = err;
            return false;
        }
        status.hook_rvas.push_back(rva);
        status.state = "installed";
        status.detail = "P1 protection analysis MidHook installed (dynamic baseReg)";
        return true;
    }

    // 8. P1 Bombing Zone Credit Entry InlineHook (ABI-clean, zero fixed internal regs/offsets)
    if (id == "p1_bombing_credit") {
        if (!mod_entry.contains("rva") || mod_entry["rva"].is_null() ||
            !mod_entry.contains("fingerprint") || !mod_entry["fingerprint"].is_string()) {
            status.detail = "Bombing credit missing entry rva/fingerprint";
            return false;
        }
        int64_t hp_off = -1;
        int64_t max_hp_off = -1;
        int64_t team_off = -1;
        int64_t offender_eid_off = -1;
        int64_t offender_army_off = -1;
        if (!read_required_offset(mod_entry, "zoneHpOffset", hp_off, err) ||
            !read_required_offset(mod_entry, "zoneMaxHpOffset", max_hp_off, err) ||
            !read_required_offset(mod_entry, "zoneTeamOffset", team_off, err) ||
            !read_offset_or_shared(mod_entry, "offenderEidOffset", g_offender_eid_off, offender_eid_off, err) ||
            !read_offset_or_shared(mod_entry, "offenderArmyOffset", g_offender_army_off, offender_army_off, err)) {
            status.detail = err;
            return false;
        }
        uint64_t rva = parse_hex_u64(mod_entry.at("rva"));
        g_bomb_hp_off = hp_off;
        g_bomb_max_hp_off = max_hp_off;
        g_bomb_team_off = team_off;
        g_bomb_offender_eid_off = offender_eid_off;
        g_bomb_offender_army_off = offender_army_off;

        BytePattern pat;
        if (!parse_hex_pattern(mod_entry.at("fingerprint").get<std::string>(), pat, err) ||
            !mgr.install_inline_hook(
                image_base + rva,
                reinterpret_cast<void*>(&detour_bombing_credit),
                pat,
                g_bomb_credit_hook,
                err
            )) {
            g_bomb_hp_off = -1;
            g_bomb_max_hp_off = -1;
            g_bomb_team_off = -1;
            g_bomb_offender_eid_off = -1;
            g_bomb_offender_army_off = -1;
            status.detail = err;
            return false;
        }
        status.hook_rvas.push_back(rva);
        status.state = "installed";
        status.detail = "P1 bombing credit entry InlineHook installed (ABI-clean, zero register assumptions)";
        return true;
    }

    // 9. P1 Script Bridges (blkGetters registrar -> get_local_attachables_profile_blk)
    if (id == "p1_script_bridges_and_hud") {
        if (!mod_entry.contains("blkGettersRegTargetRva") || !mod_entry.contains("blkGettersRegTargetFingerprint")) {
            status.detail = "Script bridge missing blkGettersRegTargetRva/Fingerprint";
            return false;
        }
        int64_t attachables_off = -1;
        if (!read_required_offset(mod_entry, "localAttachablesOffset", attachables_off, err)) {
            status.detail = err;
            return false;
        }
        if (g_world_to_econ_off < 0 || g_econ_to_state_off < 0) {
            status.detail = "Script bridge requires auto-derived World->EconContainer->EconState offsets";
            return false;
        }
        uint64_t reg_rva = parse_hex_u64(mod_entry.at("blkGettersRegTargetRva"));
        g_local_attachables_off = attachables_off;
        {
            std::scoped_lock lk(g_layout_mu);
            g_global_offsets["localAttachablesOffset"] = g_local_attachables_off;
        }
        BytePattern pat;
        if (!parse_hex_pattern(mod_entry.at("blkGettersRegTargetFingerprint").get<std::string>(), pat, err) ||
            !mgr.install_inline_hook(image_base + reg_rva, reinterpret_cast<void*>(&detour_blk_getters_registrar), pat, g_blk_reg_hook, err)) {
            g_local_attachables_off = -1;
            status.detail = err;
            return false;
        }
        status.hook_rvas.push_back(reg_rva);
        status.state = "installed";
        status.detail = "P1 blkGetters registrar bridge (get_local_attachables_profile_blk) installed";
        return true;
    }

    // 10. P1 Respawn Map Selection (selectRespawnBase online gate + 2 tactical-map painter gates)
    if (id == "p1_respawn_map_selection") {
        if (!mod_entry.contains("painterGates") || !mod_entry["painterGates"].is_array() ||
            mod_entry["painterGates"].size() < 2) {
            status.detail = "Respawn map selection missing 2 painterGates";
            return false;
        }
        auto rollback_respawn_map = [&]() {
            g_respawn_painter_hooks[1] = {};
            g_respawn_painter_hooks[0] = {};
            g_respawn_painter_pass_va = {0, 0};
            g_respawn_sel_gate_hook = {};
            g_respawn_sel_pass_va = 0;
            status.hook_rvas.clear();
        };

        if (mod_entry.contains("selectGate") && mod_entry["selectGate"].is_object()) {
            const auto& sg = mod_entry["selectGate"];
            if (!sg.value("alreadyPatched", false)) {
                if (!sg.contains("rva") || !sg.contains("passRva") || !sg.contains("fingerprint")) {
                    rollback_respawn_map();
                    status.detail = "selectGate missing rva/passRva/fingerprint";
                    return false;
                }
                const uint64_t rva = parse_hex_u64(sg.at("rva"));
                const uintptr_t pass_va = image_base + parse_hex_u64(sg.at("passRva"));
                BytePattern pat;
                if (!parse_hex_pattern(sg.at("fingerprint").get<std::string>(), pat, err)) {
                    rollback_respawn_map();
                    status.detail = "selectGate pattern error: " + err;
                    return false;
                }
                g_respawn_sel_pass_va = pass_va;
                if (!mgr.install_mid_hook(image_base + rva, &mid_respawn_select_gate, pat, g_respawn_sel_gate_hook, err)) {
                    rollback_respawn_map();
                    status.detail = "selectGate MidHook failed: " + err;
                    return false;
                }
                status.hook_rvas.push_back(rva);
            }
        }

        const auto& pgates = mod_entry["painterGates"];
        for (size_t i = 0; i < 2; ++i) {
            const auto& pg = pgates[i];
            if (pg.value("alreadyPatched", false)) {
                continue;
            }
            if (!pg.contains("rva") || !pg.contains("passRva") || !pg.contains("fingerprint")) {
                rollback_respawn_map();
                status.detail = "painterGate missing rva/passRva/fingerprint";
                return false;
            }
            const uint64_t rva = parse_hex_u64(pg.at("rva"));
            const uintptr_t pass_va = image_base + parse_hex_u64(pg.at("passRva"));
            BytePattern pat;
            if (!parse_hex_pattern(pg.at("fingerprint").get<std::string>(), pat, err)) {
                rollback_respawn_map();
                status.detail = "painterGate pattern error: " + err;
                return false;
            }
            g_respawn_painter_pass_va[i] = pass_va;
            const auto fn = (i == 0) ? &mid_respawn_painter_gate<0> : &mid_respawn_painter_gate<1>;
            if (!mgr.install_mid_hook(image_base + rva, fn, pat, g_respawn_painter_hooks[i], err)) {
                rollback_respawn_map();
                status.detail = "painterGate MidHook failed: " + err;
                return false;
            }
            status.hook_rvas.push_back(rva);
        }

        if (status.hook_rvas.empty()) {
            status.state = "already_patched";
            status.detail = "All respawn map selection gates already patched in binary";
            return true;
        }
        status.state = "installed";
        status.detail = "P1 respawn map selection MidHooks installed (" +
                        std::to_string(status.hook_rvas.size()) + " gates)";
        return true;
    }

    // Remaining P1 module awaiting live hangar facade outer-caller binding
    if (id == "p1_hangar_modifications") {
        status.state = "skipped";
        status.detail = "Symbols resolved and verified; outer-caller thread_local hangar facade binding deferred to live hangar testing";
        return true;
    }

    return std::nullopt;
}

std::optional<bool> install_p1_game_module(
    HookManager& mgr,
    uintptr_t image_base,
    const nlohmann::json& mod_entry,
    ModuleStatus& status
) {
    auto shared_layout = std::tie(
        g_unit_offsets, g_vtable_rvas, g_ammo_pool_rvas, g_ballistics_rvas,
        g_enum_values, g_global_rvas, g_global_offsets,
        g_game_mode_avail, g_game_mode, g_net_session, g_world_ptr, g_hud_ptr,
        g_eventbus_send, g_json_dtor, g_world_to_econ_off, g_econ_to_state_off,
        g_econ_to_raw_off, g_hud_mission_result_delay_off, g_offender_eid_off,
        g_offender_flags_off, g_offender_flags_mask, g_offender_army_off,
        g_enum_dr_landcrash, g_enum_dr_aircrash, g_enum_id_mpstatscreen, g_enum_id_ab9,
        g_off_unit_reason_inner, g_off_unit_eid, g_off_unit_army, g_local_attachables_off
    );
    auto previous = [&] {
        std::scoped_lock lock(g_layout_mu);
        return std::apply([](const auto&... fields) { return std::make_tuple(fields...); }, shared_layout);
    }();
    auto restore = [&] {
        std::scoped_lock lock(g_layout_mu);
        shared_layout = std::move(previous);
    };
    try {
        auto result = install_p1_module(mgr, image_base, mod_entry, status);
        if (result == false) {
            restore();
        }
        return result;
    } catch (...) {
        restore();
        throw;
    }
}

void populate_p1_hit_counts(std::vector<ModuleStatus>& statuses) {
    for (auto& s : statuses) {
        if (s.id == "p1_net_session_and_death_guard") s.hit_count = g_dg_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_air_crash_candidate") s.hit_count = g_air_crash_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_air_damage_eligibility") s.hit_count = g_severe_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_stats_and_nuclear_shortcuts") s.hit_count = g_stats_shortcut_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_nuclear_detonation") s.hit_count = g_nuke_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_replay_camera") s.hit_count = g_replay_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_protection_analysis") s.hit_count = g_pa_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_bombing_credit") s.hit_count = g_bomb_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_script_bridges_and_hud") s.hit_count = g_script_bridge_hits.load(std::memory_order_relaxed);
        else if (s.id == "p1_respawn_map_selection") s.hit_count = g_respawn_map_sel_hits.load(std::memory_order_relaxed);
    }
}

void shutdown_p1_game_modules() {
    g_dg0_hook = {};
    g_dg1_hook = {};
    g_dg0_cleanup_va = 0;
    g_dg1_cleanup_va = 0;
    g_air_crash_hook = {};
    for (auto& g : g_severe_gates) g = SevereGateConfig{};
    g_stats_call_hook = {};
    g_nuclear_shortcut_hook = {};
    g_nuke_obs_hook = {};
    g_nuke_gate_hook = {};
    g_nuke_entry_hook = {};
    g_replay_cam_hook = {};
    g_pa_hook = {};
    g_bomb_credit_hook = {};
    g_blk_reg_hook = {};
    g_respawn_painter_hooks[1] = {};
    g_respawn_painter_hooks[0] = {};
    g_respawn_painter_pass_va = {0, 0};
    g_respawn_sel_gate_hook = {};
    g_respawn_sel_pass_va = 0;
}

void reset_p1_layout_tables() {
    {
        std::scoped_lock lk(g_layout_mu);
        g_unit_offsets.clear();
        g_vtable_rvas.clear();
        g_ammo_pool_rvas.clear();
        g_ballistics_rvas.clear();
        g_enum_values.clear();
        g_global_rvas.clear();
        g_global_offsets.clear();
    }
    g_game_mode_avail = nullptr;
    g_game_mode = nullptr;
    g_net_session = nullptr;
    g_world_ptr = nullptr;
    g_hud_ptr = nullptr;
    g_eventbus_send = nullptr;
    g_json_dtor = nullptr;

    g_world_to_econ_off = -1;
    g_econ_to_state_off = -1;
    g_econ_to_raw_off = -1;
    g_hud_mission_result_delay_off = -1;
    g_offender_eid_off = -1;
    g_offender_flags_off = -1;
    g_offender_flags_mask = 0;
    g_offender_army_off = -1;

    g_enum_dr_landcrash = -1;
    g_enum_dr_aircrash = -1;
    g_enum_id_mpstatscreen = -1;
    g_enum_id_ab9 = -1;

    g_air_crash_unit_reg = RegId::None;
    g_off_unit_eid = -1;
    g_off_unit_reason_inner = -1;
    g_off_unit_army = -1;

    g_flight_menu_stat_fn = nullptr;
    g_stats_after_call_va = 0;
    g_stats_action_reg = RegId::None;
    g_nuclear_slot_reg = RegId::None;
    g_stats_action_id = 0;
    g_nuclear_slot_index = 0;

    g_nuke_origin_arg_idx = 9;
    g_nuke_flags_arg_idx = 9;
    g_nuke_flag_reg = RegId::None;
    g_nuke_seq_obj_reg = RegId::None;
    g_nuke_seq_off = -1;
    g_nuke_hud_delay_off = -1;
    g_nuke_offender_eid_off = -1;
    g_nuke_offender_army_off = -1;

    g_replay_unit_selector = nullptr;
    g_world_is_replay_off = -1;
    g_world_units_vec_off = -1;
    g_world_units_count_off = -1;
    g_world_cam_off = -1;
    g_cam_is_replay_off = -1;

    g_pa_base_reg = RegId::None;
    g_pa_field_off = -1;
    g_pa_expected_val = 1;
    g_pa_pass_va = 0;

    g_bomb_hp_off = -1;
    g_bomb_max_hp_off = -1;
    g_bomb_team_off = -1;
    g_bomb_offender_eid_off = -1;
    g_bomb_offender_army_off = -1;

    g_local_attachables_off = -1;
    g_respawn_sel_pass_va = 0;
    g_respawn_painter_pass_va = {0, 0};

    g_dg_hits.store(0, std::memory_order_relaxed);
    g_air_crash_hits.store(0, std::memory_order_relaxed);
    g_severe_hits.store(0, std::memory_order_relaxed);
    g_stats_shortcut_hits.store(0, std::memory_order_relaxed);
    g_nuke_hits.store(0, std::memory_order_relaxed);
    g_replay_hits.store(0, std::memory_order_relaxed);
    g_pa_hits.store(0, std::memory_order_relaxed);
    g_bomb_hits.store(0, std::memory_order_relaxed);
    g_script_bridge_hits.store(0, std::memory_order_relaxed);
    g_respawn_map_sel_hits.store(0, std::memory_order_relaxed);
}

bool has_das_layout_data() {
    std::scoped_lock lk(g_layout_mu);
    return !g_unit_offsets.empty() ||
           !g_vtable_rvas.empty() ||
           !g_ammo_pool_rvas.empty() ||
           !g_ballistics_rvas.empty() ||
           !g_enum_values.empty() ||
           !g_global_rvas.empty() ||
           !g_global_offsets.empty();
}

bool write_das_layout_blk(
    const RuntimeContext& ctx,
    const std::string& path,
    bool ready,
    std::string& out_err
) {
    if (path.empty()) {
        out_err = "Empty .das layout path";
        return false;
    }

    std::map<std::string, int64_t> unit_offsets;
    std::map<std::string, uint64_t> vtable_rvas;
    std::map<std::string, uint64_t> ammo_pool_rvas;
    std::map<std::string, uint64_t> ballistics_rvas;
    std::map<std::string, int64_t> enum_values;
    std::map<std::string, uint64_t> global_rvas;
    std::map<std::string, int64_t> global_offsets;
    {
        std::scoped_lock lk(g_layout_mu);
        unit_offsets.insert(g_unit_offsets.begin(), g_unit_offsets.end());
        vtable_rvas.insert(g_vtable_rvas.begin(), g_vtable_rvas.end());
        ammo_pool_rvas.insert(g_ammo_pool_rvas.begin(), g_ammo_pool_rvas.end());
        ballistics_rvas.insert(g_ballistics_rvas.begin(), g_ballistics_rvas.end());
        enum_values.insert(g_enum_values.begin(), g_enum_values.end());
        global_rvas.insert(g_global_rvas.begin(), g_global_rvas.end());
        global_offsets.insert(g_global_offsets.begin(), g_global_offsets.end());
    }

    const LivePeInfo pe = inspect_live_pe(ctx.image_base);
    const DWORD pid = GetCurrentProcessId();

    std::ostringstream oss;
    oss << "// Auto-generated at runtime by wto_native.dll before main(). Do not edit manually.\n";
    oss << "schemaVersion:i=1\n";
    oss << "ready:b=" << (ready ? "yes" : "no") << "\n";
    oss << "pid:i=" << pid << "\n";
    oss << "tier:t=\"" << escape_blk_string(ctx.requested_tier) << "\"\n";
    oss << "moduleName:t=\"" << escape_blk_string(ctx.module_name) << "\"\n";
    oss << "moduleSha256:t=\"" << escape_blk_string(ctx.module_sha256) << "\"\n";
    oss << "imageBase:i64=" << static_cast<int64_t>(ctx.image_base) << "\n";
    {
        std::ostringstream hex_ss;
        hex_ss << "0x" << std::hex << static_cast<uint64_t>(ctx.image_base);
        oss << "imageBaseHex:t=\"" << hex_ss.str() << "\"\n";
    }
    oss << "peValid:b=" << (pe.valid ? "yes" : "no") << "\n";
    oss << "peELfanew:i=" << static_cast<int64_t>(pe.e_lfanew) << "\n";
    oss << "peTimeDateStamp:i64=" << static_cast<int64_t>(pe.time_date_stamp) << "\n";
    oss << "peSizeOfImage:i64=" << static_cast<int64_t>(pe.size_of_image) << "\n";
    oss << "rdataStartRva:i64=" << static_cast<int64_t>(pe.rdata_start_rva) << "\n";
    oss << "rdataEndRva:i64=" << static_cast<int64_t>(pe.rdata_end_rva) << "\n";

    oss << "\nunitOffsets{\n";
    for (const auto& [k, v] : unit_offsets) {
        oss << "  " << k << ":i=" << v << "\n";
    }
    oss << "}\n";

    oss << "\nvtables{\n";
    for (const auto& [k, v] : vtable_rvas) {
        oss << "  " << k << ":i64=" << static_cast<int64_t>(v) << "\n";
    }
    oss << "}\n";

    oss << "\nammoPools{\n";
    for (const auto& [k, v] : ammo_pool_rvas) {
        oss << "  " << k << ":i64=" << static_cast<int64_t>(v) << "\n";
    }
    oss << "}\n";

    oss << "\nballistics{\n";
    for (const auto& [k, v] : ballistics_rvas) {
        oss << "  " << k << ":i64=" << static_cast<int64_t>(v) << "\n";
    }
    oss << "}\n";

    oss << "\nenums{\n";
    for (const auto& [k, v] : enum_values) {
        oss << "  " << k << ":i=" << v << "\n";
    }
    oss << "}\n";

    oss << "\nglobals{\n";
    for (const auto& [k, v] : global_rvas) {
        oss << "  " << k << ":i64=" << static_cast<int64_t>(v) << "\n";
    }
    for (const auto& [k, v] : global_offsets) {
        oss << "  " << k << ":i=" << v << "\n";
    }
    oss << "}\n";

    const std::wstring dst_w = utf8_to_wide_local(path);
    if (dst_w.empty()) {
        out_err = "Failed to convert .das layout path to UTF-16";
        return false;
    }

    try {
        std::filesystem::path dst_path(dst_w);
        if (dst_path.has_parent_path()) {
            std::error_code ec;
            std::filesystem::create_directories(dst_path.parent_path(), ec);
            if (ec) {
                out_err = "Failed to create parent directory for .das layout: " + ec.message();
                return false;
            }
        }
        const std::wstring tmp_w = dst_w + L".tmp." + std::to_wstring(pid);
        {
            std::ofstream ofs(tmp_w, std::ios::binary | std::ios::trunc);
            if (!ofs) {
                out_err = "Failed to open temporary .das layout file";
                return false;
            }
            const std::string payload = oss.str();
            ofs.write(payload.data(), static_cast<std::streamsize>(payload.size()));
            ofs.flush();
            if (!ofs.good()) {
                out_err = "Failed to write temporary .das layout file";
                ofs.close();
                DeleteFileW(tmp_w.c_str());
                return false;
            }
        }
        if (!MoveFileExW(tmp_w.c_str(), dst_w.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
            DWORD werr = GetLastError();
            DeleteFileW(tmp_w.c_str());
            out_err = "MoveFileExW failed for .das layout: win32=" + std::to_string(werr);
            return false;
        }
        return true;
    } catch (const std::exception& ex) {
        out_err = std::string("Exception writing .das layout: ") + ex.what();
        return false;
    }
}

void remove_das_layout_blk_if_owned(const std::string& path, uint32_t owner_pid, bool force) {
    if (path.empty()) return;
    const std::wstring dst_w = utf8_to_wide_local(path);
    if (dst_w.empty()) return;

    if (!force) {
        std::ifstream ifs(dst_w, std::ios::binary);
        if (!ifs) return;
        std::string head(1024, '\0');
        ifs.read(head.data(), static_cast<std::streamsize>(head.size()));
        head.resize(static_cast<size_t>(ifs.gcount()));
        const std::string needle = "\npid:i=" + std::to_string(owner_pid);
        const size_t pos = head.find(needle);
        if (pos == std::string::npos) return;
        const size_t end = pos + needle.size();
        if (end < head.size() && head[end] != '\n' && head[end] != '\r') return;
    }
    DeleteFileW(dst_w.c_str());
}

int64_t query_unit_offset(const std::string& field_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_unit_offsets.find(field_name);
    return (it == g_unit_offsets.end()) ? -1 : it->second;
}

uint64_t query_vtable_rva(const std::string& class_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_vtable_rvas.find(class_name);
    return (it == g_vtable_rvas.end()) ? 0 : it->second;
}

uint64_t query_ammo_pool_rva(const std::string& pool_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_ammo_pool_rvas.find(pool_name);
    return (it == g_ammo_pool_rvas.end()) ? 0 : it->second;
}

uint64_t query_ballistics_rva(const std::string& const_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_ballistics_rvas.find(const_name);
    return (it == g_ballistics_rvas.end()) ? 0 : it->second;
}

int64_t query_enum_value(const std::string& enum_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_enum_values.find(enum_name);
    return (it == g_enum_values.end()) ? -1 : it->second;
}

int64_t query_global_offset(const std::string& field_name) {
    std::scoped_lock lk(g_layout_mu);
    auto it = g_global_offsets.find(field_name);
    return (it == g_global_offsets.end()) ? -1 : it->second;
}

} // namespace wto

extern "C" {

__declspec(dllexport) int64_t __stdcall WtoQueryUnitOffset(const char* field_name) {
    if (!field_name) return -1;
    return wto::query_unit_offset(field_name);
}

__declspec(dllexport) uint64_t __stdcall WtoQueryVtableRva(const char* class_name) {
    if (!class_name) return 0;
    return wto::query_vtable_rva(class_name);
}

__declspec(dllexport) uint64_t __stdcall WtoQueryAmmoPoolRva(const char* pool_name) {
    if (!pool_name) return 0;
    return wto::query_ammo_pool_rva(pool_name);
}

__declspec(dllexport) uint64_t __stdcall WtoQueryBallisticsRva(const char* const_name) {
    if (!const_name) return 0;
    return wto::query_ballistics_rva(const_name);
}

__declspec(dllexport) int64_t __stdcall WtoQueryEnumValue(const char* enum_name) {
    if (!enum_name) return -1;
    return wto::query_enum_value(enum_name);
}

__declspec(dllexport) int64_t __stdcall WtoQueryGlobalOffset(const char* field_name) {
    if (!field_name) return -1;
    return wto::query_global_offset(field_name);
}

__declspec(dllexport) int __stdcall WtoWriteDasLayoutBlk(const char* path) {
    if (!path || !path[0]) return 0;
    std::string err;
    return wto::HookManager::instance().export_das_layout_blk(path, err) ? 1 : 0;
}

}
