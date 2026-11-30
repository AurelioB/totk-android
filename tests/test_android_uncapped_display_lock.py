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
#define LOG(...) do { fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); } while (0)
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
    g_hz = 40; g_uncapped_display_slots = VK_PRESENT_SLOTS_CONFIG_FIXED;
    observed = (runtime_display_period_observation){.effective_ns=16648602,
        .nominal_ns=16666667, .callback_calibrated=1};
    assert(uncapped_producer_period(25000000, 18) == 25000000); /* 1.50 refreshes: no quantization. */
    assert(uncapped_producer_period(25000000, 19) == 25000000); /* No duplicate reason. */
    observed.effective_ns = observed.nominal_ns = 16742000;
    assert(uncapped_producer_period(25000000, 20) == 25000000); /* Duo cannot become60fps. */
    assert(uncapped_producer_period(25000000, 21) == 25000000);
    observed.effective_ns = observed.nominal_ns = 11111111;
    assert(uncapped_producer_period(25000000, 22) == 25000000); /* 2.25 refreshes: no lock. */
    assert(uncapped_producer_period(25000000, 23) == 25000000);
    g_hz = 30;
    assert(uncapped_producer_period(33333333, 24) == 33233333); /* 30fps@90: exactly3. */
    g_hz = 40;
    assert(uncapped_producer_period(25000000, 25) == 25000000); /* Re-entry logs a new refusal. */
    assert(uncapped_producer_period(25000000, 26) == 25000000);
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
            self.assertEqual(result.stderr.count('not locked: target 25.000 ms is not a whole number of refreshes (16.649 ms)'), 1)
            self.assertEqual(result.stderr.count('not locked: target 25.000 ms is not a whole number of refreshes (16.742 ms)'), 1)
            self.assertEqual(result.stderr.count('not locked: target 25.000 ms is not a whole number of refreshes (11.111 ms)'), 2)
            print(result.stderr, end='')

    def test_android_constructor_then_launch_settings_and_logs(self):
        """Run the real registration constructor before env setup/log redirect."""
        cc = shutil.which(os.environ.get('CC', 'cc'))
        if not cc:
            self.skipTest('native C compiler required')
        source = (ROOT / 'games/totk/third_party/d2r_gfx/gfx/nvn/hle_nvn.c').read_text()
        start = source.index('static void nvn_init_slots(')
        registration = source[start:source.index('// TOTK: resolve an implemented entry', start)]
        start = source.index('static const char *const g_nops[]')
        constructor = source[start:source.index('// ---------- 窗口 / 出图', start)]
        start = source.index('static void present_cfg(')
        # Include the exact live entry, including the g_hz early-return guard.
        # The rest of present_cfg is already executed by the auto40 fixtures.
        entry = source[start:source.index('    // 有窗口仍缺省', start)] + '    (void)o;\n}\n'
        start = source.index('static uint64_t uncapped_producer_period(')
        adapter = source[start:source.index('\n#endif', start)]
        probe = r'''
#define _GNU_SOURCE
#define __ANDROID__ 1
#define TOTK_ANDROID_APP 1
#include "games/totk/third_party/d2r_gfx/host/dm.h"
#include "games/totk/runtime/present_clock.h"
#include "games/totk/android/gfx/uncapped_display_lock.h"
#include "games/totk/android/gfx/vk_present_slots.h"
#include <assert.h>
#include <stdatomic.h>
enum { MFX_OFF, NVN_NFUNC = 5 };
typedef struct { int interval; } win_t;
typedef struct { const char *name; void *fn; } nvn_impl;
static int _mh_execute_header, g_log;
static unsigned g_nsem;
static struct { void *fn; } nvn_slot[NVN_NFUNC];
static const char *nvn_names[] = {
    "nvnCommandBufferSetPatchSize", "nvnCommandBufferWaitSync",
    "nvnCommandBufferSetShaderScratchMemory", "nvnCommandBufferWaitEvent", "nvnWindowFinalize"
};
static void *nvn_real[NVN_NFUNC];
static void nvn_unimpl_entry(void) { abort(); }
static void nvn_prof_entry(void) { abort(); }
static void nvn_nop(void) {}
/* Empty semantic section: the real constructor must install all five no-ops.
 * The registry contents are irrelevant to pacing/environment initialization. */
static const void *getsectiondata(const void *image, const char *segment,
        const char *section, unsigned long *size) {
    (void)image; (void)segment; (void)section; *size = 0; return NULL;
}
static int g_uncapped_display_lock, g_uncapped_display_slots, g_hz = 30;
static int uncapped_now(void) { return 1; }
int dm_detclock_enabled(void) { return 0; }
static int mfx_enabled(void) { return MFX_OFF; }
static int (*runtime_cutscene_present_floor_active)(void);
static uint64_t refresh = 16648602;
int runtime_android_present_clock(uint64_t *callback, uint64_t *period) {
    *callback = 1000000000; *period = refresh; return 1;
}
int runtime_android_display_period_observe(runtime_display_period_observation *out) {
    *out = (runtime_display_period_observation){.effective_ns = refresh,
        .nominal_ns = refresh, .callback_calibrated = 1}; return 1;
}
'''
        probe += registration + constructor + entry + adapter
        probe += r'''
int main(int argc, char **argv) {
    assert(argc == 3);
    for (unsigned i = 0; i < NVN_NFUNC; i++) assert(nvn_slot[i].fn == (void *)nvn_nop);
    /* Android loads settings.env/totk.env and opens its log AFTER ELF init. */
    assert(freopen(argv[2], "w", stderr));
    int on = !strcmp(argv[1], "on") || !strcmp(argv[1], "auto") || !strcmp(argv[1], "invalid-auto");
    if (!strcmp(argv[1], "default")) assert(!unsetenv("TOTK_UNCAPPED_DISPLAY_LOCK"));
    else assert(!setenv("TOTK_UNCAPPED_DISPLAY_LOCK", "1", 1)); /* settings.env equivalent */
    if (!on && strcmp(argv[1], "default")) assert(!setenv("TOTK_UNCAPPED_DISPLAY_LOCK", "0", 1)); /* developer override */
    int auto40 = !strcmp(argv[1], "auto") || !strcmp(argv[1], "invalid-auto");
    assert(!setenv("TOTK_PRESENT_SLOTS", auto40 ? "auto" : "1", 1));
    assert(!setenv("TOTK_UNCAPPED", !strcmp(argv[1], "invalid-auto") ? "0" : "1", 1));
    assert(!setenv("TOTK_UNCAPPED_HZ", auto40 ? "40" : "30", 1));
    if (auto40) { g_hz = 40; refresh = 8333333; }
    win_t window = {.interval = 1};
    present_cfg(&window); /* g_hz was preconfigured: init must precede its guard. */
    assert(g_uncapped_display_lock == on);
    uint64_t target = 1000000000ull / (unsigned)g_hz;
    uint64_t expected = !strcmp(argv[1], "on") ? 33197204 :
        !strcmp(argv[1], "auto") ? 24899999 : target;
    assert(uncapped_producer_period(target, 1000000000) == expected);
    /* Launch-only means no re-read or second startup/unchanged-period log. */
    assert(!setenv("TOTK_UNCAPPED_DISPLAY_LOCK", on ? "0" : "1", 1));
    assert(!setenv("TOTK_PRESENT_SLOTS", "0", 1));
    present_cfg(&window);
    assert(g_uncapped_display_lock == on);
    assert(uncapped_producer_period(target, 2000000000) == expected);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='display-lock-startup-') as directory:
            path = Path(directory) / 'probe.c'
            binary = Path(directory) / 'probe'
            path.write_text(probe)
            result = subprocess.run([cc, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                                     '-I', str(ROOT), str(path), '-o', str(binary)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for mode in ('default', 'off', 'on', 'auto', 'invalid-auto'):
                with self.subTest(mode=mode):
                    log = Path(directory) / f'{mode}.log'
                    env = dict(os.environ, TOTK_UNCAPPED_DISPLAY_LOCK='0' if mode in ('on', 'auto', 'invalid-auto') else '1')
                    env.pop('DM_NVN_PROF', None)
                    result = subprocess.run([str(binary), mode, str(log)], env=env,
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn('[totk-display-lock]', result.stderr)  # pre-launch constructor sink
                    text = log.read_text()
                    on = mode in ('on', 'auto', 'invalid-auto')
                    banner = f'[totk-display-lock] TOTK_UNCAPPED_DISPLAY_LOCK={int(on)} '
                    self.assertEqual(text.count(banner), 1, text)
                    self.assertEqual(text.count('[totk-display-lock] period='), int(on), text)
                    if mode in ('on', 'auto'):
                        period = 33197204 if mode == 'on' else 24899999
                        self.assertIn(f'period={period} ns ', text)
                        self.assertIn('source=Choreographer; locked', text)
                    print(f'Android constructor/launch fixture mode={mode}: {text}', end='')
