/* SPDX-License-Identifier: Apache-2.0 */
#include "slot_policy.h"

#include <string.h>

struct span {
    const char *data;
    size_t len;
};

struct resolver {
    enum tapas_slot selected;
    unsigned int seen[2];
    struct tapas_slot_result *result;
};

static int is_space(char c)
{
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' ||
           c == '\f' || c == '\v';
}

static struct span trim(struct span s)
{
    while (s.len && is_space(s.data[0])) {
        ++s.data;
        --s.len;
    }
    while (s.len && is_space(s.data[s.len - 1]))
        --s.len;
    return s;
}

static int equals(struct span s, const char *literal)
{
    size_t len = strlen(literal);
    return s.len == len && memcmp(s.data, literal, len) == 0;
}

static unsigned int key_id(struct span key)
{
    if (equals(key, "androidboot.slot_suffix"))
        return 1U;
    if (equals(key, "androidboot.slot"))
        return 2U;
    return 0U;
}

static int valid_key(struct span key)
{
    size_t i;
    if (!key.len)
        return 0;
    for (i = 0; i < key.len; ++i) {
        unsigned char c = (unsigned char)key.data[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

static enum tapas_slot_status record_value(
    struct resolver *r, unsigned int source, unsigned int id,
    struct span value, int allow_single_quote)
{
    enum tapas_slot slot;
    size_t i;

    if (value.len && (value.data[0] == '"' ||
                     (allow_single_quote && value.data[0] == '\''))) {
        char quote = value.data[0];
        if (value.len < 2 || value.data[value.len - 1] != quote)
            return TAPAS_SLOT_INVALID;
        ++value.data;
        value.len -= 2;
    }
    for (i = 0; i < value.len; ++i) {
        if (value.data[i] == '"' || value.data[i] == '\'' || value.data[i] == '\\')
            return TAPAS_SLOT_INVALID;
    }
    if (equals(value, id == 1U ? "_a" : "a"))
        slot = TAPAS_SLOT_A;
    else if (equals(value, id == 1U ? "_b" : "b"))
        slot = TAPAS_SLOT_B;
    else
        return TAPAS_SLOT_INVALID;

    if (r->selected != TAPAS_SLOT_UNKNOWN && r->selected != slot)
        return TAPAS_SLOT_CONFLICT;
    if (r->seen[source] & id)
        return TAPAS_SLOT_DUPLICATE;
    r->seen[source] |= id;
    r->selected = slot;
    if (source == 0U)
        ++r->result->cmdline_declarations;
    else
        ++r->result->bootconfig_declarations;
    return TAPAS_SLOT_OK;
}

static enum tapas_slot_status cmdline_token(struct resolver *r, struct span token)
{
    const char *assignment;
    struct span key, value;
    unsigned int id;

    if (token.len && token.data[0] == '"') {
        if (token.len < 2 || token.data[token.len - 1] != '"')
            return TAPAS_SLOT_INVALID;
        ++token.data;
        token.len -= 2;
        /* A quoted complete argument cannot also contain partial/internal
         * quoting. Accept the canonical form rather than guessing how mixed
         * quoting would be interpreted by a later kernel/userspace parser. */
        if (memchr(token.data, '"', token.len))
            return TAPAS_SLOT_INVALID;
    }
    assignment = memchr(token.data, '=', token.len);
    key.data = token.data;
    key.len = assignment ? (size_t)(assignment - token.data) : token.len;
    /* Reject partial key quoting instead of hiding a possible declaration. */
    if (memchr(key.data, '"', key.len))
        return TAPAS_SLOT_INVALID;
    id = key_id(key);
    if (!id)
        return TAPAS_SLOT_OK;
    if (!assignment)
        return TAPAS_SLOT_INVALID;
    value.data = assignment + 1;
    value.len = token.len - key.len - 1;
    return record_value(r, 0U, id, value, 0);
}

static enum tapas_slot_status parse_cmdline(
    struct resolver *r, const char *data, size_t len)
{
    size_t pos = 0;
    while (pos < len) {
        size_t start;
        int quoted = 0;
        enum tapas_slot_status status;
        while (pos < len && is_space(data[pos]))
            ++pos;
        if (pos == len)
            break;
        start = pos;
        while (pos < len) {
            if (data[pos] == '"')
                quoted = !quoted;
            else if (!quoted && is_space(data[pos]))
                break;
            ++pos;
        }
        if (quoted)
            return TAPAS_SLOT_INVALID;
        status = cmdline_token(r, (struct span){data + start, pos - start});
        if (status != TAPAS_SLOT_OK)
            return status;
    }
    return TAPAS_SLOT_OK;
}

static enum tapas_slot_status bootconfig_statement(
    struct resolver *r, struct span statement)
{
    const char *assignment;
    struct span key, value;
    unsigned int id;
    statement = trim(statement);
    if (!statement.len)
        return TAPAS_SLOT_OK;
    assignment = memchr(statement.data, '=', statement.len);
    key.data = statement.data;
    key.len = assignment ? (size_t)(assignment - statement.data) : statement.len;
    key = trim(key);
    if (!valid_key(key))
        return TAPAS_SLOT_INVALID;
    id = key_id(key);
    if (!id)
        return TAPAS_SLOT_OK;
    if (!assignment)
        return TAPAS_SLOT_INVALID;
    value.data = assignment + 1;
    value.len = statement.len - (size_t)(value.data - statement.data);
    return record_value(r, 1U, id, trim(value), 1);
}

static enum tapas_slot_status parse_bootconfig(
    struct resolver *r, const char *data, size_t len)
{
    size_t pos = 0;
    while (pos < len) {
        size_t start = pos;
        char quote = 0;
        enum tapas_slot_status status;
        while (pos < len) {
            char c = data[pos];
            if (quote) {
                if (c == '\\' || c == '\n' || c == '\r')
                    return TAPAS_SLOT_INVALID;
                if (c == quote)
                    quote = 0;
            } else if (c == '"' || c == '\'') {
                quote = c;
            } else if (c == '{' || c == '}') {
                return TAPAS_SLOT_INVALID;
            } else if (c == ';' || c == '\n' || c == '#') {
                break;
            }
            ++pos;
        }
        if (quote)
            return TAPAS_SLOT_INVALID;
        status = bootconfig_statement(r, (struct span){data + start, pos - start});
        if (status != TAPAS_SLOT_OK)
            return status;
        if (pos < len && data[pos] == '#') {
            while (pos < len && data[pos] != '\n')
                ++pos;
        }
        if (pos < len)
            ++pos;
    }
    return TAPAS_SLOT_OK;
}

static int valid_input(const char *data, size_t len)
{
    size_t i;
    if (len > TAPAS_SLOT_MAX_INPUT_BYTES || (len && !data))
        return 0;
    for (i = 0; i < len; ++i) {
        unsigned char c = (unsigned char)data[i];
        if ((c < 32U && !is_space((char)c)) || c == 127U)
            return 0;
    }
    return 1;
}

enum tapas_slot_status tapas_slot_resolve(
    const char *cmdline, size_t cmdline_len,
    const char *bootconfig, size_t bootconfig_len,
    struct tapas_slot_result *result)
{
    struct resolver r;
    enum tapas_slot_status status;
    if (!result)
        return TAPAS_SLOT_INVALID;
    *result = (struct tapas_slot_result){TAPAS_SLOT_UNKNOWN, 0U, 0U};
    if (!valid_input(cmdline, cmdline_len) || !valid_input(bootconfig, bootconfig_len))
        return TAPAS_SLOT_INVALID;
    r = (struct resolver){TAPAS_SLOT_UNKNOWN, {0U, 0U}, result};
    status = parse_cmdline(&r, cmdline, cmdline_len);
    if (status == TAPAS_SLOT_OK)
        status = parse_bootconfig(&r, bootconfig, bootconfig_len);
    if (status != TAPAS_SLOT_OK)
        return status;
    if (r.selected == TAPAS_SLOT_UNKNOWN)
        return TAPAS_SLOT_MISSING;
    result->slot = r.selected;
    return TAPAS_SLOT_OK;
}
