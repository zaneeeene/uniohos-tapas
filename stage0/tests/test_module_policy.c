/* SPDX-License-Identifier: Apache-2.0 */
#include "module_policy.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static size_t output[TAPAS_MODULE_MAX_COUNT];
static size_t output_count;
static struct tapas_modules_result result;

static enum tapas_modules_status plan(const struct tapas_module *modules,
                                     size_t count,
                                     const size_t *seeds, size_t seed_count)
{
    /* Set stale success state to verify all failure paths clear it. */
    output_count = 99;
    result.planned_count = 99;
    result.loaded_count = 99;
    result.load_error = 99;
    return tapas_modules_plan_required(modules, count, seeds, seed_count,
                                        output, TAPAS_MODULE_MAX_COUNT,
                                        &output_count, &result);
}

static void failed(enum tapas_modules_status status)
{
    assert(result.status == status);
    assert(output_count == 0);
    assert(result.planned_count == 0);
    assert(result.loaded_count == 0);
    assert(result.load_error == 0);
}

static void diamond_and_multiple_seeds(void)
{
    const size_t left[] = {0}, right[] = {0}, top[] = {1, 2};
    const size_t seeds[] = {3, 4};
    const struct tapas_module modules[] = {
        {"base", NULL, 0}, {"left", left, 1}, {"right", right, 1},
        {"top", top, 2}, {"other", NULL, 0}, {"unselected", NULL, 0}
    };
    const size_t expected[] = {0, 1, 2, 3, 4};
    assert(plan(modules, 6, seeds, 2) == TAPAS_MODULES_OK);
    assert(output_count == 5 && result.planned_count == 5);
    assert(memcmp(output, expected, sizeof(expected)) == 0);
    assert(result.module_index == TAPAS_MODULE_NO_INDEX);
    assert(result.dependency_index == TAPAS_MODULE_NO_INDEX);
    assert(result.loaded_count == 0 && result.load_error == 0);
}

static void cycle_and_unreachable_cycle(void)
{
    const size_t a[] = {1}, b[] = {0}, seed[] = {2};
    const struct tapas_module modules[] = {
        {"a", a, 1}, {"b", b, 1}, {"unrelated_seed", NULL, 0}
    };
    assert(plan(modules, 3, seed, 1) == TAPAS_MODULES_CYCLE);
    failed(TAPAS_MODULES_CYCLE);
    assert(result.module_index == 1 && result.dependency_index == 0);
    {
        const size_t self[] = {0}, first[] = {0};
        const struct tapas_module self_module[] = {{"self", self, 1}};
        assert(plan(self_module, 1, first, 1) == TAPAS_MODULES_CYCLE);
        failed(TAPAS_MODULES_CYCLE);
    }
}

static void invalid_dependencies(void)
{
    const size_t bad[] = {99}, repeated[] = {0, 0}, seed[] = {1};
    struct tapas_module modules[] = {{"base", NULL, 0}, {"consumer", bad, 1}};
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_INVALID_DEPENDENCY);
    failed(TAPAS_MODULES_INVALID_DEPENDENCY);
    assert(result.module_index == 1 && result.dependency_index == 99);
    modules[1].dependencies = NULL;
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_INVALID_DEPENDENCY);
    failed(TAPAS_MODULES_INVALID_DEPENDENCY);
    assert(result.dependency_index == TAPAS_MODULE_NO_INDEX);
    modules[1].dependencies = repeated;
    modules[1].dependency_count = 2;
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_DUPLICATE_DEPENDENCY);
    failed(TAPAS_MODULES_DUPLICATE_DEPENDENCY);
    modules[1].dependency_count = 3;
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_LIMIT);
    failed(TAPAS_MODULES_LIMIT);
}

static void invalid_names_and_collisions(void)
{
    const size_t seed[] = {0};
    struct tapas_module modules[] = {{"qcom-wdt", NULL, 0}, {"qcom_wdt", NULL, 0}};
    const char *invalid[] = {"", "../wdt", "wdt.ko", "wdt/child", "a b", "a\n", NULL};
    char long_name[TAPAS_MODULE_MAX_NAME + 2];
    size_t i;
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_DUPLICATE_NAME);
    failed(TAPAS_MODULES_DUPLICATE_NAME);
    assert(result.module_index == 1 && result.dependency_index == 0);
    modules[1].name = "qcom-wdt";
    assert(plan(modules, 2, seed, 1) == TAPAS_MODULES_DUPLICATE_NAME);
    failed(TAPAS_MODULES_DUPLICATE_NAME);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        modules[0].name = invalid[i];
        assert(plan(modules, 1, seed, 1) == TAPAS_MODULES_INVALID_NAME);
        failed(TAPAS_MODULES_INVALID_NAME);
    }
    memset(long_name, 'a', sizeof(long_name));
    long_name[sizeof(long_name) - 1] = '\0';
    modules[0].name = long_name;
    assert(plan(modules, 1, seed, 1) == TAPAS_MODULES_INVALID_NAME);
    failed(TAPAS_MODULES_INVALID_NAME);
    long_name[TAPAS_MODULE_MAX_NAME] = '\0';
    assert(plan(modules, 1, seed, 1) == TAPAS_MODULES_OK);
}

static void seeds_capacity_and_arguments(void)
{
    const struct tapas_module modules[] = {{"base", NULL, 0}};
    const size_t seed[] = {0}, bad[] = {1}, repeated[] = {0, 0};
    assert(plan(modules, 1, NULL, 0) == TAPAS_MODULES_MISSING_SEED);
    failed(TAPAS_MODULES_MISSING_SEED);
    assert(plan(modules, 1, bad, 1) == TAPAS_MODULES_INVALID_SEED);
    failed(TAPAS_MODULES_INVALID_SEED);
    assert(result.module_index == 1);
    assert(plan(NULL, 0, seed, 1) == TAPAS_MODULES_INVALID_SEED);
    failed(TAPAS_MODULES_INVALID_SEED);
    assert(plan(modules, 1, repeated, 2) == TAPAS_MODULES_DUPLICATE_SEED);
    failed(TAPAS_MODULES_DUPLICATE_SEED);
    assert(plan(NULL, 1, seed, 1) == TAPAS_MODULES_INVALID_ARGUMENT);
    failed(TAPAS_MODULES_INVALID_ARGUMENT);
    assert(plan(modules, 1, NULL, 1) == TAPAS_MODULES_INVALID_ARGUMENT);
    failed(TAPAS_MODULES_INVALID_ARGUMENT);
    output_count = 99;
    assert(tapas_modules_plan_required(modules, 1, seed, 1, NULL, 0,
                                      &output_count, &result) == TAPAS_MODULES_CAPACITY);
    failed(TAPAS_MODULES_CAPACITY);
    assert(tapas_modules_plan_required(modules, 1, seed, 1, NULL, 1,
                                      &output_count, &result) == TAPAS_MODULES_INVALID_ARGUMENT);
    failed(TAPAS_MODULES_INVALID_ARGUMENT);
    assert(tapas_modules_plan_required(modules, 1, seed, 1, output, 1,
                                      NULL, &result) == TAPAS_MODULES_INVALID_ARGUMENT);
    assert(result.planned_count == 0);
    output_count = 99;
    assert(tapas_modules_plan_required(modules, 1, seed, 1, output, 1,
                                      &output_count, NULL) == TAPAS_MODULES_INVALID_ARGUMENT);
    assert(output_count == 0);
    assert(plan(modules, TAPAS_MODULE_MAX_COUNT + 1u, seed, 1) == TAPAS_MODULES_LIMIT);
    failed(TAPAS_MODULES_LIMIT);
    assert(plan(modules, 1, seed, TAPAS_MODULE_MAX_COUNT + 1u) == TAPAS_MODULES_LIMIT);
    failed(TAPAS_MODULES_LIMIT);
}

struct loads {
    size_t called;
    size_t seen[TAPAS_MODULE_MAX_COUNT];
    size_t fail_index;
};

static int loader(size_t index, const struct tapas_module *module, void *context)
{
    struct loads *loads = context;
    assert(module->name != NULL);
    loads->seen[loads->called++] = index;
    return index == loads->fail_index ? -17 : 0;
}

static void load_failure_stops_and_success_counts(void)
{
    const size_t second[] = {0}, third[] = {1}, seed[] = {2};
    const struct tapas_module modules[] = {
        {"base", NULL, 0}, {"second", second, 1}, {"third", third, 1}
    };
    struct loads loads = {0, {0}, 1};
    assert(tapas_modules_load_required(modules, 3, seed, 1, loader, &loads,
                                      &result) == TAPAS_MODULES_LOAD_FAILED);
    assert(loads.called == 2 && loads.seen[0] == 0 && loads.seen[1] == 1);
    assert(result.loaded_count == 1 && result.planned_count == 3);
    assert(result.module_index == 1 && result.load_error == -17);
    loads.called = 0;
    loads.fail_index = TAPAS_MODULE_NO_INDEX;
    assert(tapas_modules_load_required(modules, 3, seed, 1, loader, &loads,
                                      &result) == TAPAS_MODULES_OK);
    assert(loads.called == 3 && loads.seen[2] == 2);
    assert(result.loaded_count == 3 && result.planned_count == 3);
    assert(result.module_index == TAPAS_MODULE_NO_INDEX && result.load_error == 0);
    loads.called = 0;
    assert(tapas_modules_load_required(modules, 3, NULL, 0, loader, &loads,
                                      &result) == TAPAS_MODULES_MISSING_SEED);
    assert(loads.called == 0 && result.planned_count == 0);
    assert(tapas_modules_load_required(modules, 3, seed, 1, NULL, &loads,
                                      &result) == TAPAS_MODULES_INVALID_ARGUMENT);
    assert(loads.called == 0 && result.loaded_count == 0);
    assert(tapas_modules_load_required(modules, 3, seed, 1, loader, &loads,
                                      NULL) == TAPAS_MODULES_INVALID_ARGUMENT);
    assert(loads.called == 0);
}

static void bounded_maximum_depth_and_edges(void)
{
    struct tapas_module modules[TAPAS_MODULE_MAX_COUNT];
    char names[TAPAS_MODULE_MAX_COUNT][16];
    size_t dependencies[TAPAS_MODULE_MAX_COUNT][17];
    const size_t seed[] = {TAPAS_MODULE_MAX_COUNT - 1};
    size_t i, j;
    for (i = 0; i < TAPAS_MODULE_MAX_COUNT; ++i) {
        int written = snprintf(names[i], sizeof(names[i]), "module_%zu", i);
        assert(written > 0 && (size_t)written < sizeof(names[i]));
        modules[i].name = names[i];
        modules[i].dependencies = dependencies[i];
        modules[i].dependency_count = i == 0 ? 0 : 1;
        dependencies[i][0] = i == 0 ? 0 : i - 1;
    }
    assert(plan(modules, TAPAS_MODULE_MAX_COUNT, seed, 1) == TAPAS_MODULES_OK);
    assert(output_count == TAPAS_MODULE_MAX_COUNT);
    for (i = 0; i < output_count; ++i)
        assert(output[i] == i);
    /* 512 * 17 exceeds the edge bound, despite each row being individually
     * small and every dependency index being in range. */
    for (i = 0; i < TAPAS_MODULE_MAX_COUNT; ++i) {
        modules[i].dependency_count = 17;
        for (j = 0; j < 17; ++j)
            dependencies[i][j] = j;
    }
    assert(plan(modules, TAPAS_MODULE_MAX_COUNT, seed, 1) == TAPAS_MODULES_LIMIT);
    failed(TAPAS_MODULES_LIMIT);
}

int main(void)
{
    diamond_and_multiple_seeds();
    cycle_and_unreachable_cycle();
    invalid_dependencies();
    invalid_names_and_collisions();
    seeds_capacity_and_arguments();
    load_failure_stops_and_success_counts();
    bounded_maximum_depth_and_edges();
    assert(strcmp(tapas_modules_status_name(TAPAS_MODULES_LOAD_FAILED), "load-failed") == 0);
    assert(strcmp(tapas_modules_status_name((enum tapas_modules_status)-1), "unknown-status") == 0);
    puts("module policy: 7 test groups passed; no device operations performed");
    return 0;
}
