/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TAPAS_MODULE_POLICY_H
#define TAPAS_MODULE_POLICY_H

#include <stddef.h>

#define TAPAS_MODULE_MAX_COUNT 512u
#define TAPAS_MODULE_MAX_EDGES 8192u
#define TAPAS_MODULE_MAX_NAME 127u
#define TAPAS_MODULE_NO_INDEX ((size_t)-1)

/* Plain module identities, without a path, .ko suffix, or compression suffix.
 * Names accept ASCII letters, digits, '_' and '-'. '-' and '_' identify the
 * same kernel module, so supplying both spellings is an error.
 *
 * Dependencies must be complete caller-reviewed hard prerequisites. This
 * policy cannot infer missing metadata, softdeps, built-ins, symbol providers,
 * hardware requirements, module ABI, or readiness from their absence.
 */
struct tapas_module {
    const char *name;
    const size_t *dependencies;
    size_t dependency_count;
};

enum tapas_modules_status {
    TAPAS_MODULES_OK = 0,
    TAPAS_MODULES_INVALID_ARGUMENT,
    TAPAS_MODULES_LIMIT,
    TAPAS_MODULES_INVALID_NAME,
    TAPAS_MODULES_DUPLICATE_NAME,
    TAPAS_MODULES_INVALID_DEPENDENCY,
    TAPAS_MODULES_DUPLICATE_DEPENDENCY,
    TAPAS_MODULES_CYCLE,
    TAPAS_MODULES_MISSING_SEED,
    TAPAS_MODULES_INVALID_SEED,
    TAPAS_MODULES_DUPLICATE_SEED,
    TAPAS_MODULES_CAPACITY,
    TAPAS_MODULES_LOAD_FAILED
};

struct tapas_modules_result {
    enum tapas_modules_status status;
    size_t module_index;
    size_t dependency_index;
    size_t planned_count;
    size_t loaded_count;
    int load_error;
};

/* Validate the entire supplied graph, including nodes unreachable from seeds.
 * Return the selected hard-dependency closure in dependency-first order,
 * preserving seed and dependency declaration order where possible. Each node
 * appears once. No allocation, I/O, module loading or handoff occurs.
 *
 * A nonempty explicit seed list is mandatory. On every planning failure,
 * *order_count and result->planned_count are zero; order contents are invalid.
 * result and order_count must be non-NULL. Other pointers may be NULL only
 * when their corresponding count/capacity is zero. Input memory must be valid
 * for the declared lengths and remain immutable for the call's duration.
 */
enum tapas_modules_status tapas_modules_plan_required(
    const struct tapas_module *modules, size_t module_count,
    const size_t *seeds, size_t seed_count,
    size_t *order, size_t order_capacity, size_t *order_count,
    struct tapas_modules_result *result);

typedef int (*tapas_module_load_callback)(size_t module_index,
                                          const struct tapas_module *module,
                                          void *context);

/* Re-plan and validate before invoking a caller-supplied loader. Every selected
 * node is required: a nonzero callback result immediately stops the sequence.
 * loaded_count counts only successful callbacks; planned_count remains the
 * validated closure's size after a callback failure. This function itself
 * provides no kernel loader, device operation or handoff. OK only means all
 * supplied callbacks reported success; it is not hardware/boot verification.
 * Callback code must not mutate modules, dependencies, seeds or their strings.
 */
enum tapas_modules_status tapas_modules_load_required(
    const struct tapas_module *modules, size_t module_count,
    const size_t *seeds, size_t seed_count,
    tapas_module_load_callback load, void *context,
    struct tapas_modules_result *result);

const char *tapas_modules_status_name(enum tapas_modules_status status);

#endif
