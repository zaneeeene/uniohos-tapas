/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TAPAS_STAGE0_SLOT_POLICY_H
#define TAPAS_STAGE0_SLOT_POLICY_H

#include <stddef.h>

#define TAPAS_SLOT_MAX_INPUT_BYTES ((size_t)65536)

enum tapas_slot {
    TAPAS_SLOT_UNKNOWN = 0,
    TAPAS_SLOT_A,
    TAPAS_SLOT_B
};

enum tapas_slot_status {
    TAPAS_SLOT_OK = 0,
    TAPAS_SLOT_MISSING,
    TAPAS_SLOT_INVALID,
    TAPAS_SLOT_CONFLICT,
    TAPAS_SLOT_DUPLICATE
};

struct tapas_slot_result {
    enum tapas_slot slot;
    unsigned int cmdline_declarations;
    unsigned int bootconfig_declarations;
};

/* Resolve an explicitly declared active slot; this never assigns stock/test
 * ownership or performs device I/O. Lengths exclude any terminating NUL.
 * NULL is accepted only with length zero. Each input is bounded by the limit
 * above; embedded NUL/control bytes and unmatched quotes are invalid.
 *
 * Supported exact keys and values:
 *   androidboot.slot_suffix = _a | _b
 *   androidboot.slot        =  a |  b
 * Cmdline uses whitespace-separated key=value arguments, with optional double
 * quotes around a complete argument or its value. Bootconfig accepts flat
 * key=value statements, optional single/double-quoted values, newline/semicolon
 * separators and # comments. Nested bootconfig blocks and quoted escapes are
 * unsupported and rejected. Use the flat /proc/bootconfig representation.
 * Unrelated keys/flags are ignored, not substring-matched.
 *
 * The same key repeated within either source is rejected even when identical.
 * Agreement between distinct keys or between sources is accepted. A conflicting
 * valid value returns CONFLICT; malformed values return INVALID. Every failure
 * leaves result->slot UNKNOWN. Counts record valid declarations encountered
 * before failure and must not be interpreted as a successful resolution.
 */
enum tapas_slot_status tapas_slot_resolve(
    const char *cmdline, size_t cmdline_len,
    const char *bootconfig, size_t bootconfig_len,
    struct tapas_slot_result *result);

#endif
