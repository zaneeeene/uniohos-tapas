/* SPDX-License-Identifier: Apache-2.0 */
#include "module_policy.h"

#include <string.h>

struct frame {
    size_t node;
    size_t next_dependency;
};

static void result_init(struct tapas_modules_result *result)
{
    result->status = TAPAS_MODULES_INVALID_ARGUMENT;
    result->module_index = TAPAS_MODULE_NO_INDEX;
    result->dependency_index = TAPAS_MODULE_NO_INDEX;
    result->planned_count = 0;
    result->loaded_count = 0;
    result->load_error = 0;
}

static enum tapas_modules_status fail(struct tapas_modules_result *result,
                                      enum tapas_modules_status status,
                                      size_t module, size_t dependency)
{
    result->status = status;
    result->module_index = module;
    result->dependency_index = dependency;
    return status;
}

static int valid_name(const char *name)
{
    size_t i;
    if (name == NULL || name[0] == '\0')
        return 0;
    for (i = 0; i <= TAPAS_MODULE_MAX_NAME; ++i) {
        unsigned char c = (unsigned char)name[i];
        if (c == '\0')
            return 1;
        if (i == TAPAS_MODULE_MAX_NAME ||
            !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return 0;
    }
    return 0;
}

static int same_identity(const char *left, const char *right)
{
    size_t i;
    /* Called only for already-validated, bounded, terminated names. */
    for (i = 0; i <= TAPAS_MODULE_MAX_NAME; ++i) {
        unsigned char a = (unsigned char)left[i];
        unsigned char b = (unsigned char)right[i];
        if (a == '-')
            a = '_';
        if (b == '-')
            b = '_';
        if (a != b)
            return 0;
        if (a == '\0')
            return 1;
    }
    return 0;
}

/* Bounded iterative DFS avoids recursion and preserves dependency order.
 * The optional output is private until all graph/seed/capacity checks pass.
 */
static enum tapas_modules_status visit(
    const struct tapas_module *modules, size_t root,
    unsigned char *color, size_t *order, size_t *count,
    struct tapas_modules_result *result)
{
    struct frame stack[TAPAS_MODULE_MAX_COUNT];
    size_t depth = 0;
    if (color[root] == 2)
        return TAPAS_MODULES_OK;
    color[root] = 1;
    stack[depth].node = root;
    stack[depth].next_dependency = 0;
    ++depth;
    while (depth != 0) {
        struct frame *current = &stack[depth - 1];
        size_t node = current->node;
        if (current->next_dependency == modules[node].dependency_count) {
            color[node] = 2;
            if (order != NULL)
                order[(*count)++] = node;
            --depth;
        } else {
            size_t dependency = modules[node].dependencies[
                current->next_dependency++];
            if (color[dependency] == 1)
                return fail(result, TAPAS_MODULES_CYCLE, node, dependency);
            if (color[dependency] == 0) {
                color[dependency] = 1;
                stack[depth].node = dependency;
                stack[depth].next_dependency = 0;
                ++depth;
            }
        }
    }
    return TAPAS_MODULES_OK;
}

enum tapas_modules_status tapas_modules_plan_required(
    const struct tapas_module *modules, size_t module_count,
    const size_t *seeds, size_t seed_count,
    size_t *order, size_t order_capacity, size_t *order_count,
    struct tapas_modules_result *result)
{
    unsigned char color[TAPAS_MODULE_MAX_COUNT] = {0};
    size_t temporary[TAPAS_MODULE_MAX_COUNT];
    size_t count = 0, edges = 0, i, j, k;
    enum tapas_modules_status status;

    if (order_count != NULL)
        *order_count = 0;
    if (result == NULL)
        return TAPAS_MODULES_INVALID_ARGUMENT;
    result_init(result);
    if (order_count == NULL || (modules == NULL && module_count != 0) ||
        (seeds == NULL && seed_count != 0) ||
        (order == NULL && order_capacity != 0))
        return result->status;
    if (module_count > TAPAS_MODULE_MAX_COUNT ||
        seed_count > TAPAS_MODULE_MAX_COUNT)
        return fail(result, TAPAS_MODULES_LIMIT,
                    TAPAS_MODULE_NO_INDEX, TAPAS_MODULE_NO_INDEX);
    if (seed_count == 0)
        return fail(result, TAPAS_MODULES_MISSING_SEED,
                    TAPAS_MODULE_NO_INDEX, TAPAS_MODULE_NO_INDEX);
    for (i = 0; i < module_count; ++i) {
        if (!valid_name(modules[i].name))
            return fail(result, TAPAS_MODULES_INVALID_NAME,
                        i, TAPAS_MODULE_NO_INDEX);
        for (j = 0; j < i; ++j) {
            if (same_identity(modules[i].name, modules[j].name))
                return fail(result, TAPAS_MODULES_DUPLICATE_NAME, i, j);
        }
        if (modules[i].dependency_count > module_count ||
            modules[i].dependency_count > TAPAS_MODULE_MAX_EDGES - edges)
            return fail(result, TAPAS_MODULES_LIMIT,
                        i, TAPAS_MODULE_NO_INDEX);
        edges += modules[i].dependency_count;
        if (modules[i].dependency_count != 0 &&
            modules[i].dependencies == NULL)
            return fail(result, TAPAS_MODULES_INVALID_DEPENDENCY,
                        i, TAPAS_MODULE_NO_INDEX);
        for (j = 0; j < modules[i].dependency_count; ++j) {
            size_t dependency = modules[i].dependencies[j];
            if (dependency >= module_count)
                return fail(result, TAPAS_MODULES_INVALID_DEPENDENCY,
                            i, dependency);
            for (k = 0; k < j; ++k) {
                if (modules[i].dependencies[k] == dependency)
                    return fail(result, TAPAS_MODULES_DUPLICATE_DEPENDENCY,
                                i, dependency);
            }
        }
    }
    for (i = 0; i < seed_count; ++i) {
        if (seeds[i] >= module_count)
            return fail(result, TAPAS_MODULES_INVALID_SEED,
                        seeds[i], TAPAS_MODULE_NO_INDEX);
        for (j = 0; j < i; ++j) {
            if (seeds[j] == seeds[i])
                return fail(result, TAPAS_MODULES_DUPLICATE_SEED,
                            seeds[i], TAPAS_MODULE_NO_INDEX);
        }
    }
    /* Unreachable malformed components are not silently accepted. */
    for (i = 0; i < module_count; ++i) {
        status = visit(modules, i, color, NULL, &count, result);
        if (status != TAPAS_MODULES_OK)
            return status;
    }
    memset(color, 0, sizeof(color));
    for (i = 0; i < seed_count; ++i) {
        status = visit(modules, seeds[i], color, temporary, &count, result);
        if (status != TAPAS_MODULES_OK)
            return status;
    }
    if (count > order_capacity)
        return fail(result, TAPAS_MODULES_CAPACITY,
                    TAPAS_MODULE_NO_INDEX, TAPAS_MODULE_NO_INDEX);
    memcpy(order, temporary, count * sizeof(*order));
    *order_count = count;
    result->planned_count = count;
    result->status = TAPAS_MODULES_OK;
    return TAPAS_MODULES_OK;
}

enum tapas_modules_status tapas_modules_load_required(
    const struct tapas_module *modules, size_t module_count,
    const size_t *seeds, size_t seed_count,
    tapas_module_load_callback load, void *context,
    struct tapas_modules_result *result)
{
    size_t order[TAPAS_MODULE_MAX_COUNT], count = 0, i;
    enum tapas_modules_status status;
    if (result == NULL)
        return TAPAS_MODULES_INVALID_ARGUMENT;
    result_init(result);
    if (load == NULL)
        return result->status;
    status = tapas_modules_plan_required(modules, module_count, seeds,
                                         seed_count, order,
                                         TAPAS_MODULE_MAX_COUNT, &count,
                                         result);
    if (status != TAPAS_MODULES_OK)
        return status;
    for (i = 0; i < count; ++i) {
        int error = load(order[i], &modules[order[i]], context);
        if (error != 0) {
            result->load_error = error;
            return fail(result, TAPAS_MODULES_LOAD_FAILED,
                        order[i], TAPAS_MODULE_NO_INDEX);
        }
        ++result->loaded_count;
    }
    return TAPAS_MODULES_OK;
}

const char *tapas_modules_status_name(enum tapas_modules_status status)
{
    switch (status) {
    case TAPAS_MODULES_OK: return "ok";
    case TAPAS_MODULES_INVALID_ARGUMENT: return "invalid-argument";
    case TAPAS_MODULES_LIMIT: return "limit";
    case TAPAS_MODULES_INVALID_NAME: return "invalid-name";
    case TAPAS_MODULES_DUPLICATE_NAME: return "duplicate-name";
    case TAPAS_MODULES_INVALID_DEPENDENCY: return "invalid-dependency";
    case TAPAS_MODULES_DUPLICATE_DEPENDENCY: return "duplicate-dependency";
    case TAPAS_MODULES_CYCLE: return "cycle";
    case TAPAS_MODULES_MISSING_SEED: return "missing-seed";
    case TAPAS_MODULES_INVALID_SEED: return "invalid-seed";
    case TAPAS_MODULES_DUPLICATE_SEED: return "duplicate-seed";
    case TAPAS_MODULES_CAPACITY: return "capacity";
    case TAPAS_MODULES_LOAD_FAILED: return "load-failed";
    }
    return "unknown-status";
}
