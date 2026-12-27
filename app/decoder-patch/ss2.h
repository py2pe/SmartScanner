// SPDX-License-Identifier: GPL-3.0-or-later
// Optional lab bridge for SmartScanner, no effect unless an explicit pipe is set.
#ifndef DSD_SMARTSCANNER_FRAME_H
#define DSD_SMARTSCANNER_FRAME_H
#include <dsd-neo/core/call_state.h>
#include <dsd-neo/core/access_code.h>
#include <dsd-neo/core/receive_types.h>
#include <dsd-neo/core/state.h>
#include <dsd-neo/core/synctype_ids.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <inttypes.h>

static inline int ss_frame_fd(void) {
    const char* env = getenv("SMARTSCANNER_FRAME_FD");
    if (!env || !*env) return -1;
    char* end = NULL;
    long fd = strtol(env, &end, 10);
    return end && !*end && fd >= 3 && fd <= 1024 ? (int)fd : -1;
}
static inline const char* ss_protocol(int p) {
    if (DSD_SYNC_IS_P25P1(p)) return "p25";
    if (DSD_SYNC_IS_P25P2(p)) return "p25p2";
    if (DSD_SYNC_IS_DMR(p)) return "dmr";
    if (DSD_SYNC_IS_NXDN(p)) return "nxdn";
    if (DSD_SYNC_IS_TETRA(p)) return "tetra";
    return NULL;
}
static inline void ss_emit_frame(const dsd_state* state, int slot, int protocol, const float* floats,
                                 const int16_t* shorts, size_t count) {
    int fd = ss_frame_fd();
    const char* name = ss_protocol(protocol);
    if (fd < 0 || !name || count == 0 || count > 240 || (!floats && !shorts) || slot < 0 || slot > 1) return;
    dsd_scan_observation_origin origin;
    if (!dsd_state_scan_observation_origin(state, &origin)
        || !dsd_state_scan_observation_is_current(state, &origin)) return;
    dsd_call_snapshot call;
    if (dsd_call_state_get(state, (uint8_t)slot, &call) <= 0 || !call.epoch
        || call.phase != DSD_CALL_PHASE_ACTIVE || call.kind == DSD_CALL_KIND_DATA
        || call.crypto != DSD_CALL_CRYPTO_CLEAR || call.receive_verdict == DSD_RECEIVE_CHECKING
        || call.receive_verdict == DSD_RECEIVE_REJECTED) return;
    if (dsd_call_state_protocol_family(call.protocol) != dsd_call_state_protocol_family(protocol)
        && !(DSD_SYNC_IS_P25(call.protocol) && DSD_SYNC_IS_P25(protocol))) return;
    // Metadata is strictly from this call's reception, never an older carrier.
    uint8_t kind = 0, variant = 0;
    uint16_t code = 0;
    uint32_t tg = 0;
    uint64_t source = 0;
    if (call.rx_gen == dsd_state_reception_generation(state)
        && ss_protocol(call.protocol) != NULL
        && strcmp(ss_protocol(call.protocol), name) == 0) {
        dsd_access_code_current(state, call.protocol, call.service_options,
                                call.has_service_metadata, &kind, &code);
        if (call.heard_noted && call.heard_variant != DSD_HEARD_TG_NONE) {
            variant = call.heard_variant;
            tg = call.heard_id;
        }
        if (!call.source_doubted && dsd_call_state_source_learnable(state, &call)) source = call.ota_source_id;
    }
    char line[1400];
    int pos = snprintf(line, sizeof(line),
                       "SS2 %s %d %" PRIu64 " %zu %u %u %u %" PRIu32 " %" PRIu64 " ",
                       name, slot, (uint64_t)call.epoch, count,
                       (unsigned)kind, (unsigned)code, (unsigned)variant, tg, source);
    if (pos < 0 || (size_t)pos + count * 4 + 1 > sizeof(line)) return;
    const char* hex = "0123456789abcdef";
    for (size_t i = 0; i < count; ++i) {
        float x = floats ? floats[i] : (float)shorts[i];
        if (!(x >= -32768.0f && x <= 32767.0f)) x = x > 32767.0f ? 32767.0f : x < -32768.0f ? -32768.0f : 0.0f;
        uint16_t u = (uint16_t)(int16_t)x;
        line[pos++] = hex[(u >> 4) & 15]; line[pos++] = hex[u & 15];
        line[pos++] = hex[(u >> 12) & 15]; line[pos++] = hex[(u >> 8) & 15];
    }
    line[pos++] = '\n';
    // Linux pipe record is smaller than PIPE_BUF and is consumed by SmartScanner.
    ssize_t written = write(fd, line, (size_t)pos);
    (void)written;
}
#endif
