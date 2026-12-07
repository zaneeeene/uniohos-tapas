/* SPDX-License-Identifier: Apache-2.0 */
#include "../slot_policy.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct test_case {
    const char *name;
    const char *cmdline;
    const char *bootconfig;
    enum tapas_slot_status status;
    enum tapas_slot slot;
};

static unsigned int checks;

static void require(int condition, const char *name)
{
    ++checks;
    if (!condition) {
        fprintf(stderr, "FAIL: %s\n", name);
        exit(1);
    }
}

static void table_tests(void)
{
    static const struct test_case cases[] = {
        {"suffix a", "console=tty0 androidboot.slot_suffix=_a", "", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"suffix b", "androidboot.slot_suffix=_b", "", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"slot a", "androidboot.slot=a", "", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"slot b", "", "androidboot.slot = b\n", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"quoted cmd value", "androidboot.slot_suffix=\"_b\"", "", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"quoted argument", "\"androidboot.slot_suffix=_a\"", "", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"bootconfig canonical", "", "androidboot.slot_suffix = \"_a\"\n", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"bootconfig single quotes", "", "androidboot.slot = 'b'", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"CRLF and comments", "", "# header\r\nandroidboot.slot_suffix = \"_b\"; # comment\nfoo = \"bar\"\n", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"cross-source agreement", "androidboot.slot_suffix=_a", "androidboot.slot_suffix = \"_a\"", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"two aliases agree", "androidboot.slot_suffix=_b androidboot.slot=b", "", TAPAS_SLOT_OK, TAPAS_SLOT_B},
        {"unrelated quoted text", "note=\"androidboot.slot_suffix=_b\" androidboot.slot=a", "note = \"androidboot.slot=_b;#{}\"", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"empty", "", "", TAPAS_SLOT_MISSING, TAPAS_SLOT_UNKNOWN},
        {"prefix is unrelated", "xandroidboot.slot_suffix=_a androidboot.slot_suffix_extra=_b", "", TAPAS_SLOT_MISSING, TAPAS_SLOT_UNKNOWN},
        {"comment is unrelated", "", "# androidboot.slot_suffix=_a\n", TAPAS_SLOT_MISSING, TAPAS_SLOT_UNKNOWN},
        {"unrelated flag", "quiet ro", "flag\n", TAPAS_SLOT_MISSING, TAPAS_SLOT_UNKNOWN},
        {"cross-source conflict", "androidboot.slot_suffix=_a", "androidboot.slot_suffix = \"_b\"", TAPAS_SLOT_CONFLICT, TAPAS_SLOT_UNKNOWN},
        {"alias conflict", "androidboot.slot=a androidboot.slot_suffix=_b", "", TAPAS_SLOT_CONFLICT, TAPAS_SLOT_UNKNOWN},
        {"duplicate same source", "androidboot.slot_suffix=_a androidboot.slot_suffix=_a", "", TAPAS_SLOT_DUPLICATE, TAPAS_SLOT_UNKNOWN},
        {"duplicate bootconfig", "", "androidboot.slot = a; androidboot.slot = a", TAPAS_SLOT_DUPLICATE, TAPAS_SLOT_UNKNOWN},
        {"conflicting duplicate", "androidboot.slot=b androidboot.slot=a", "", TAPAS_SLOT_CONFLICT, TAPAS_SLOT_UNKNOWN},
        {"unknown suffix", "androidboot.slot_suffix=_c", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"suffix requires underscore", "androidboot.slot_suffix=a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"slot excludes underscore", "androidboot.slot=_a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"empty suffix", "androidboot.slot_suffix=", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"empty quoted suffix", "", "androidboot.slot_suffix=\"\"", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"bare recognized key", "androidboot.slot_suffix", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"bare bootconfig key", "", "androidboot.slot", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"suffix prefix rejected", "androidboot.slot_suffix=_a_extra", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"quoted spaces rejected", "androidboot.slot_suffix=\"_a \"", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"cmdline unterminated quote", "androidboot.slot_suffix=\"_a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"bootconfig unterminated quote", "", "androidboot.slot_suffix = \"_a", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"quote after valid declaration", "androidboot.slot=a note=\"unclosed", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"trailing assignment data", "", "androidboot.slot_suffix = _a more = value", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"array is not one slot", "", "androidboot.slot_suffix = _a, _b", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"no substring parsing", "", "note=androidboot.slot_suffix=_a", TAPAS_SLOT_MISSING, TAPAS_SLOT_UNKNOWN},
        {"partial key quotes", "\"androidboot.slot_suffix\"=_a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"internal whole-argument quotes", "\"androidboot.slot_suffix=\"_a\"\"", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"concatenated value quotes", "androidboot.slot_suffix=_\"a\"", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"quoted key pieces", "androidboot.\"slot\"=a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"unrelated key suffix", "androidboot.slot_extra=b androidboot.slot=a", "", TAPAS_SLOT_OK, TAPAS_SLOT_A},
        {"cmdline spaced assignment", "androidboot.slot =a", "", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"bootconfig missing equals", "", "androidboot.slot a", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"unsupported nesting", "", "androidboot { slot_suffix = \"_a\"; }", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"unsupported override", "", "androidboot.slot_suffix := \"_a\"", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"quoted escape rejected", "", "androidboot.slot_suffix = \"_\\a\"", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"value cannot hide second key", "androidboot.slot=a", "androidboot.slot_suffix = \"_a; androidboot.slot=b\"", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN},
        {"multiline value rejected", "", "androidboot.slot_suffix = \"_a\n\"", TAPAS_SLOT_INVALID, TAPAS_SLOT_UNKNOWN}
    };
    size_t i;
    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        struct tapas_slot_result result = {TAPAS_SLOT_B, 99U, 99U};
        enum tapas_slot_status status = tapas_slot_resolve(
            cases[i].cmdline, strlen(cases[i].cmdline),
            cases[i].bootconfig, strlen(cases[i].bootconfig), &result);
        require(status == cases[i].status, cases[i].name);
        require(result.slot == cases[i].slot, cases[i].name);
    }
}

static void bounded_input_tests(void)
{
    static const char raw[] = {'a', 'n', 'd', 'r', 'o', 'i', 'd', 'b', 'o', 'o', 't',
                               '.', 's', 'l', 'o', 't', '=', 'a'};
    static const char nul_input[] = "androidboot.slot=a\0androidboot.slot=b";
    static const char control_input[] = "androidboot.slot=a\001";
    struct tapas_slot_result result;
    char *limit = malloc(TAPAS_SLOT_MAX_INPUT_BYTES);
    const char *decl = "androidboot.slot=a";
    size_t i;

    require(tapas_slot_resolve(raw, sizeof(raw), NULL, 0, &result) == TAPAS_SLOT_OK,
            "unterminated buffer with exact length");
    require(result.slot == TAPAS_SLOT_A, "bounded raw slot");
    require(tapas_slot_resolve(raw, sizeof(raw) - 1, NULL, 0, &result) == TAPAS_SLOT_INVALID,
            "truncated recognized value");
    require(result.slot == TAPAS_SLOT_UNKNOWN, "truncated input clears slot");
    require(tapas_slot_resolve(nul_input, sizeof(nul_input) - 1, NULL, 0, &result) == TAPAS_SLOT_INVALID,
            "embedded NUL cannot hide conflict");
    require(tapas_slot_resolve(NULL, 0, nul_input, sizeof(nul_input) - 1, &result) == TAPAS_SLOT_INVALID,
            "embedded bootconfig NUL");
    require(tapas_slot_resolve(control_input, sizeof(control_input) - 1, NULL, 0, &result) == TAPAS_SLOT_INVALID,
            "non-whitespace control byte");
    require(tapas_slot_resolve(NULL, 1, NULL, 0, &result) == TAPAS_SLOT_INVALID,
            "NULL cmdline nonzero length");
    require(tapas_slot_resolve(NULL, 0, NULL, 1, &result) == TAPAS_SLOT_INVALID,
            "NULL bootconfig nonzero length");
    require(tapas_slot_resolve(NULL, 0, NULL, 0, &result) == TAPAS_SLOT_MISSING,
            "NULL empty inputs");
    require(tapas_slot_resolve(raw, sizeof(raw), NULL, 0, NULL) == TAPAS_SLOT_INVALID,
            "NULL result");
    require(limit != NULL, "allocate bounded fixture");
    memset(limit, ' ', TAPAS_SLOT_MAX_INPUT_BYTES);
    memcpy(limit, decl, strlen(decl));
    require(tapas_slot_resolve(limit, TAPAS_SLOT_MAX_INPUT_BYTES, NULL, 0, &result) == TAPAS_SLOT_OK,
            "maximum accepted length");
    require(tapas_slot_resolve(limit, TAPAS_SLOT_MAX_INPUT_BYTES + 1, NULL, 0, &result) == TAPAS_SLOT_INVALID,
            "oversized cmdline refused before reading");
    require(tapas_slot_resolve(NULL, 0, limit, TAPAS_SLOT_MAX_INPUT_BYTES + 1, &result) == TAPAS_SLOT_INVALID,
            "oversized bootconfig refused before reading");
    free(limit);

    /* Sweep every truncation of a recognized quoted assignment: only its full
     * length may resolve. Shorter unknown prefixes must never select a slot. */
    decl = "androidboot.slot_suffix=\"_b\"";
    for (i = 0; i < strlen(decl); ++i) {
        enum tapas_slot_status status = tapas_slot_resolve(decl, i, NULL, 0, &result);
        require(status != TAPAS_SLOT_OK, "cmdline prefix does not resolve");
        require(result.slot == TAPAS_SLOT_UNKNOWN, "cmdline prefix clears slot");
        status = tapas_slot_resolve(NULL, 0, decl, i, &result);
        require(status != TAPAS_SLOT_OK, "bootconfig prefix does not resolve");
        require(result.slot == TAPAS_SLOT_UNKNOWN, "bootconfig prefix clears slot");
    }
}

static void count_and_reset_tests(void)
{
    const char *cmd = "androidboot.slot_suffix=_a androidboot.slot=a";
    const char *bc = "androidboot.slot_suffix = '_a'; androidboot.slot = a";
    struct tapas_slot_result result;
    require(tapas_slot_resolve(cmd, strlen(cmd), bc, strlen(bc), &result) == TAPAS_SLOT_OK,
            "all four declarations agree");
    require(result.cmdline_declarations == 2U && result.bootconfig_declarations == 2U,
            "declaration counts");
    require(tapas_slot_resolve(NULL, 0, NULL, 0, &result) == TAPAS_SLOT_MISSING,
            "later invocation independent");
    require(result.slot == TAPAS_SLOT_UNKNOWN && result.cmdline_declarations == 0U &&
            result.bootconfig_declarations == 0U, "result resets between calls");
}

int main(void)
{
    table_tests();
    bounded_input_tests();
    count_and_reset_tests();
    printf("slot_policy: %u checks passed\n", checks);
    return 0;
}
