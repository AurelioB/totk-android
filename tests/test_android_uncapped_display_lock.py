"""Exercise the production own-clock adapter; no Android, GPU, sleeps or game."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UncappedDisplayLock(unittest.TestCase):
    def test_production_adapter(self):
        cc = shutil.which(os.environ.get('CC', 'cc'))
        if not cc:
            self.skipTest('native C compiler required')
        source = (ROOT / 'games/totk/third_party/d2r_gfx/gfx/nvn/hle_nvn.c').read_text()
        start = source.index('static uint64_t uncapped_producer_period(')
        adapter = source[start:source.index('\n#endif', start)]
        probe = r'''
#define __ANDROID__ 1
#define TOTK_ANDROID_APP 1
#include "games/totk/runtime/present_clock.h"
#include "games/totk/android/gfx/uncapped_display_lock.h"
#include "games/totk/android/gfx/vk_present_slots.h"
#include <assert.h>
#include <stdio.h>
#define LOG(...) fprintf(stderr, __VA_ARGS__)
enum { MFX_OFF, MFX_HALF };
static int g_uncapped_display_lock, g_uncapped_display_slots, g_hz = 30;
static int uncapped = 1, deterministic, mfx, cutscene, ready = 1;
static runtime_display_period_observation observed;
static int uncapped_now(void) { return uncapped; }
static int dm_detclock_enabled(void) { return deterministic; }
static int mfx_enabled(void) { return mfx; }
static int floor_active(void) { return cutscene; }
static int (*runtime_cutscene_present_floor_active)(void) = floor_active;
int runtime_android_present_clock(uint64_t *callback, uint64_t *refresh) {
    *callback = 1000000000; *refresh = observed.effective_ns; return ready;
}
int runtime_android_display_period_observe(runtime_display_period_observation *out) {
    *out = observed; return 1;
}
'''
        probe += adapter
        probe += r'''
int main(void) {
    const uint64_t target = 33333333;
    observed = (runtime_display_period_observation){.effective_ns=16648602, .nominal_ns=16666667};
    g_uncapped_display_slots = VK_PRESENT_SLOTS_CONFIG_FIXED;
    assert(uncapped_producer_period(target, 1) == target); /* Default off. */
    g_uncapped_display_lock = 1;
    assert(uncapped_producer_period(target, 2) == target); /* Nominal warm-up. */
    observed.callback_calibrated = 1;
    assert(uncapped_producer_period(target, 3) == 33197204);
    observed.callback_calibrated = 0; observed.fence_calibrated = 1;
    assert(uncapped_producer_period(target, 4) == 33197204);
    cutscene = 1;
    assert(uncapped_producer_period(target, 5) == target);
    assert(uncapped_producer_period(33333333, 6) == 33333333);
    cutscene = 0; g_uncapped_display_slots = 0;
    assert(uncapped_producer_period(target, 7) == target);
    g_uncapped_display_slots = VK_PRESENT_SLOTS_CONFIG_FIXED;
    uncapped = 0; assert(uncapped_producer_period(target, 8) == target); uncapped = 1;
    deterministic = 1; assert(uncapped_producer_period(target, 9) == target); deterministic = 0;
    mfx = MFX_HALF; assert(uncapped_producer_period(target, 10) == target); mfx = MFX_OFF;
    ready = 0; assert(uncapped_producer_period(target, 11) == target); ready = 1;
    g_hz = 40; g_uncapped_display_slots = VK_PRESENT_SLOTS_CONFIG_AUTO40;
    assert(uncapped_producer_period(25000000, 12) == 25000000); /* auto40@60: no slots. */
    observed.effective_ns = observed.nominal_ns = 8333333;
    observed.callback_calibrated = observed.fence_calibrated = 0;
    assert(uncapped_producer_period(25000000, 13) == 25000000); /* mode-change warm-up. */
    observed.callback_calibrated = 1;
    assert(uncapped_producer_period(25000000, 14) == 24899999);
    assert(uncapped_producer_period(33333333, 15) == 33333333); /* 40 cutscene floor. */
    cutscene = 1; assert(uncapped_producer_period(25000000, 16) == 25000000); cutscene = 0;
    observed.effective_ns = 1;
    assert(uncapped_producer_period(25000000, 17) == 25000000);
    g_hz = 120; g_uncapped_display_slots = 0;
    assert(uncapped_producer_period(8333333, 18) == 8333333); /* Unlimited/slot0. */
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='display-lock-') as directory:
            path = Path(directory) / 'probe.c'
            binary = Path(directory) / 'probe'
            path.write_text(probe)
            for command in ([cc, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                             '-I', str(ROOT), str(path), '-o', str(binary)], [str(binary)]):
                result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
