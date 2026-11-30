/* Host mechanism evidence, not a panel/GPU timing prediction. */
#include "uncapped_display_lock.h"
#include "vk_present_slots.h"
#include <assert.h>
#include <stdio.h>

static void periods(void) {
    const uint64_t refreshes[] = {16648602, 16742000, 8333333, 11111111};
    const unsigned expected[][4] = {{2, 2, 4, 3}, {2, 1, 3, 2}};
    assert(!uncapped_display_lock_config(NULL));
    assert(!uncapped_display_lock_config("0") && !uncapped_display_lock_config("true"));
    assert(uncapped_display_lock_config("1"));
    for (unsigned rate = 0; rate < 2; rate++) for (unsigned i = 0; i < 4; i++) {
        uint64_t target = 1000000000ull / (rate ? 40 : 30), refresh = refreshes[i];
        uncapped_display_lock p = {0};
        assert(uncapped_display_lock_period(&p, target, refresh, refresh, 0, 1) == target);
        uint64_t period = uncapped_display_lock_period(&p, target, refresh, refresh, 1, 2);
        uint64_t slot = refresh * expected[rate][i], margin = slot * 3000 / 1000000;
        if (margin < 100000) margin = 100000;
        int whole = !rate || i == 2;
        assert(p.ticks == expected[rate][i]);
        if (whole) assert(!p.non_integral && period == slot - margin && period < slot);
        else assert(p.non_integral && !p.period_ns && period == target);
        printf("target=%u refresh=%llu n=%u period=%llu margin=%llu %s\n", rate ? 40 : 30,
            (unsigned long long)refresh, p.ticks, (unsigned long long)period,
            (unsigned long long)(whole ? margin : 0), whole ? "locked" : "not-whole/fixed");
        /* Both directions cross an untrusted new-mode warm-up first. */
        assert(uncapped_display_lock_period(&p, target, 8333333, 8333333, 0, 3) == target);
        period = uncapped_display_lock_period(&p, target, 8333333, 8333333, 1, 4);
        assert(p.ticks == (rate ? 3u : 4u) && period < p.ticks * 8333333ull);
        assert(uncapped_display_lock_period(&p, target, 16648602, 16666667, 0, 5) == target);
        period = uncapped_display_lock_period(&p, target, 16648602, 16666667, 1, 6);
        if (rate) {
            assert(p.non_integral && period == target); /* 40fps@60 cannot become30fps. */
            period = uncapped_display_lock_period(&p, target, 8333333, 8333333, 1, 6);
            assert(!p.non_integral && p.ticks == 3 && period < 3 * 8333333ull);
        } else assert(!p.non_integral && p.ticks == 2 && period < 2 * 16648602ull);
        /* Same-epoch upward changes are time- and amplitude-bounded. */
        uint64_t before = period;
        uint64_t nominal = rate ? 8333333 : 16666667;
        uint64_t larger = rate ? 8336000 : 16742000;
        assert(uncapped_display_lock_period(&p, target, larger, nominal, 1, 7) == before);
        period = uncapped_display_lock_period(&p, target, larger, nominal, 1, 1000000006);
        uint64_t desired = p.ticks * larger; margin = desired * 3000 / 1000000;
        desired -= margin < 100000 ? 100000 : margin;
        uint64_t ceiling = before + UNCAPPED_DISPLAY_LOCK_SLEW_NS;
        assert(period == (desired < ceiling ? desired : ceiling));
        uint64_t smaller = rate ? 8330000 : 16600000;
        period = uncapped_display_lock_period(&p, target, smaller, nominal, 1, 1000000007);
        desired = p.ticks * smaller; margin = desired * 3000 / 1000000;
        desired -= margin < 100000 ? 100000 : margin;
        assert(period == desired); /* Immediate margin-adjusted safety ceiling. */
        if (rate) assert(period == 24890000);
        const uint64_t invalid[] = {0, 1, 1000000, 1000000000, UINT64_MAX};
        for (unsigned j = 0; j < sizeof invalid / sizeof *invalid; j++)
            assert(uncapped_display_lock_period(&p, target, invalid[j], invalid[j], 1, 9) == target);
        assert(uncapped_display_lock_period(&p, target, 40000000, 8333333, 1, 10) == target);
    }
}

static void whole_number_boundaries(void) {
    uncapped_display_lock p = {0};
    /* Inclusive3% of n refreshes; one nanosecond outside either edge refuses.
     * Returning to an integer cadence must clear the refusal and old state. */
    assert(uncapped_display_lock_period(&p, 30900000, 10000000, 10000000, 1, 1) == 29900000);
    assert(p.ticks == 3 && !p.non_integral);
    assert(uncapped_display_lock_period(&p, 30900001, 10000000, 10000000, 1, 2) == 30900001);
    assert(p.non_integral && !p.period_ns);
    assert(uncapped_display_lock_period(&p, 29100000, 10000000, 10000000, 1, 3) == 29900000);
    assert(p.ticks == 3 && !p.non_integral);
    assert(uncapped_display_lock_period(&p, 29099999, 10000000, 10000000, 1, 4) == 29099999);
    assert(p.non_integral && !p.period_ns);
    assert(uncapped_display_lock_period(&p, 30000000, 10000000, 10000000, 1, 5) == 29900000);
    assert(!p.non_integral && p.ticks == 3);
}

static unsigned simulate(uint64_t refresh, int locked, unsigned jitter_ms) {
    const uint64_t base = 1000000000, target = 33333333;
    uncapped_display_lock clock = {0}; vk_present_slots slots = {0};
    uint64_t period = locked ? uncapped_display_lock_period(&clock, target, refresh, refresh, 1, base) : target;
    uint64_t scheduled = base, previous = 0;
    unsigned misses = 0; uint32_t random = 0x71c3a95;
    for (unsigned frame = 0; frame < 10000; frame++) {
        /* Zero-mean arrival jitter, not a cumulative random walk in frequency.
         * One queued-frame backpressure bounds lead to one game period. */
        random = random * 1664525u + 1013904223u;
        int64_t jitter = (int64_t)(random % (2 * jitter_ms * 1000000u + 1)) - jitter_ms * 1000000;
        uint64_t arrival = (uint64_t)((int64_t)scheduled + jitter);
        if (previous && arrival + 2 * refresh < previous) arrival = previous - 2 * refresh;
        uint64_t callback = base - refresh + (arrival - (base - refresh)) / refresh * refresh;
        vk_present_slot slot = vk_present_slots_reserve(&slots, 1, callback, refresh, 2, arrival);
        assert(slot.mode == VK_PRESENT_SLOTS_ACTIVE);
        misses += arrival > slot.desired_ns;
        previous = slot.desired_ns;
        scheduled += period;
        if (scheduled + 2 * refresh < previous) scheduled = previous - 2 * refresh;
    }
    return misses;
}
int main(void) {
    periods();
    whole_number_boundaries();
    const uint64_t refreshes[] = {16648602, 16742000};
    for (unsigned i = 0; i < 2; i++) for (unsigned jitter = 1; jitter <= 2; jitter++) {
        unsigned fixed = simulate(refreshes[i], 0, jitter), locked = simulate(refreshes[i], 1, jitter);
        printf("simulation refresh=%llu jitter=+/-%ums frames=10000 fixed_misses=%u (%.2f%%) locked_misses=%u (%.2f%%)\n",
            (unsigned long long)refreshes[i], jitter, fixed, fixed / 100.0, locked, locked / 100.0);
        assert(locked <= fixed && locked == 0);
    }
    puts("uncapped display-lock fixtures passed");
    return 0;
}
