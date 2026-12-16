#!/usr/bin/env python3
"""Exercise the shared key, power-source and OLED preference policy."""
from pathlib import Path
from _support import source_file, component_includes
import os
import subprocess
import tempfile
from _support import extract_function as extract
from _support import cases

TEST = r'''
#include "factory_system.h"
#include <assert.h>
#include <string.h>
static void usb_policy(void) {
    factory_system_state_t state = {.source = FACTORY_POWER_USB};
    factory_usb_state_t usb = {0};
    /* A charging source cannot establish a USB data connection. */
    assert(factory_usb_update(&usb, &state, false, false, 0));
    assert(state.usb_known && !state.usb_connected && state.usb_power_only);
    assert(state.usb_generation == 1 && !state.usb_power_only_generation);
    assert(!factory_usb_update(&usb, &state, false, false, 499));
    assert(!state.usb_power_only_generation);
    factory_usb_update(&usb, &state, false, false, 500);
    assert(state.usb_power_only_generation == 1);
    factory_usb_update(&usb, &state, false, false, 10000);
    assert(state.usb_power_only_generation == 1);
    /* Full/near-zero current is inconclusive, not another cable insertion. */
    state.source = FACTORY_POWER_UNKNOWN;
    assert(!factory_usb_update(&usb, &state, false, false, 11000));
    assert(!state.usb_power_only);
    state.source = FACTORY_POWER_USB;
    assert(!factory_usb_update(&usb, &state, false, false, 12000));
    assert(state.usb_power_only_generation == 1);
    /* A new power-only insertion after battery use still wakes the device. */
    state.source = FACTORY_POWER_BATTERY;
    factory_usb_update(&usb, &state, true, true, 13000);
    state.source = FACTORY_POWER_USB;
    assert(factory_usb_update(&usb, &state, true, true, 14000));
    factory_usb_update(&usb, &state, true, true, 17000);
    assert(!state.usb_connected && state.usb_power_only_generation == 2);
    /* Only completed, active enumeration illuminates the data icon. */
    assert(factory_usb_update(&usb, &state, true, false, 18000));
    assert(state.usb_connected && !state.usb_power_only && state.usb_generation == 2);
    assert(!factory_usb_update(&usb, &state, true, true, 19000));
    assert(!state.usb_connected && !state.usb_power_only);
    factory_usb_update(&usb, &state, true, true, 30000);
    assert(state.usb_power_only_generation == 2);
    state.source = FACTORY_POWER_UNKNOWN;
    assert(!factory_usb_update(&usb, &state, true, true, 31000));
    state.source = FACTORY_POWER_USB;
    assert(!factory_usb_update(&usb, &state, true, true, 32000));
    assert(!state.usb_power_only); /* Host suspend must not blame the cable. */
    /* Enumeration during the grace period cancels the charge-only hint. */
    memset(&usb, 0, sizeof(usb));
    memset(&state, 0, sizeof(state));
    state.source = FACTORY_POWER_USB;
    factory_usb_update(&usb, &state, false, false, 0);
    factory_usb_update(&usb, &state, true, false, 500);
    factory_usb_update(&usb, &state, true, false, 6000);
    assert(state.usb_connected && !state.usb_power_only_generation);
    /* Unknown power on startup never fabricates a charging-only hint. */
    memset(&usb, 0, sizeof(usb));
    memset(&state, 0, sizeof(state));
    factory_usb_update(&usb, &state, false, false, 0);
    factory_usb_update(&usb, &state, false, false, 10000);
    assert(!state.usb_connected && !state.usb_power_only_generation);
}
int main(void) {
    usb_policy();
    factory_preferences_t p = factory_preferences_default();
    assert(factory_preferences_valid(&p) && p.volume == 100 && p.brightness == 80);
    assert(factory_effective_brightness(&p, false) == 80);
    assert(factory_preferences_set(&p, FACTORY_SETTING_ECO, 1));
    assert(factory_effective_brightness(&p, false) == 30 && p.brightness == 80);
    assert(factory_effective_brightness(&p, true) == 20);
    /* Block every eco-mode edit without overwriting the normal setting. */
    for (unsigned value = 10; value <= 100; value += 10) {
        assert(!factory_preferences_set(&p, FACTORY_SETTING_BRIGHTNESS, value));
        assert(p.brightness == 80 && p.eco);
    }
    assert(factory_preferences_set(&p, FACTORY_SETTING_ECO, 0));
    assert(factory_effective_brightness(&p, false) == 80);
    for (unsigned value = 10; value <= 100; value += 10) {
        assert(factory_preferences_set(&p, FACTORY_SETTING_BRIGHTNESS, value));
        for (unsigned cycle = 0; cycle < 3; ++cycle) {
            assert(factory_preferences_set(&p, FACTORY_SETTING_ECO, 1));
            assert(factory_effective_brightness(&p, false) == (value > 30 ? 30 : value));
            assert(!factory_preferences_set(&p, FACTORY_SETTING_BRIGHTNESS, 30));
            assert(p.brightness == value);
            assert(factory_preferences_set(&p, FACTORY_SETTING_ECO, 0));
            assert(factory_effective_brightness(&p, false) == value);
        }
    }
    assert(factory_preferences_set(&p, FACTORY_SETTING_BRIGHTNESS, 10));
    assert(factory_preferences_set(&p, FACTORY_SETTING_VOLUME, 0));
    assert(!factory_preferences_set(&p, FACTORY_SETTING_VOLUME, 101));
    assert(!factory_preferences_set(&p, FACTORY_SETTING_BRIGHTNESS, 0));
    assert(!factory_preferences_set(&p, FACTORY_SETTING_ECO, 2));
    p.brightness = 255; assert(!factory_preferences_valid(&p));
    p.brightness = 80;
    const uint8_t sleep_ok[] = {0, 15, 20, 30};
    for (unsigned i = 0; i < 4; ++i) {
        p.auto_sleep_seconds = sleep_ok[i];
        assert(factory_preferences_valid(&p));
    }
    const uint8_t sleep_bad[] = {1, 10, 45, 255};
    for (unsigned i = 0; i < 4; ++i) {
        p.auto_sleep_seconds = sleep_bad[i];
        assert(!factory_preferences_valid(&p));
    }
    assert(factory_power_classify(true, false, 0, 0, 0) == FACTORY_POWER_USB);
    assert(factory_power_classify(false, true, 9, 3900, -50) == FACTORY_POWER_BATTERY);
    assert(factory_power_classify(false, true, 8, 4200, 12) == FACTORY_POWER_USB);
    assert(factory_power_classify(false, true, 8, 4200, 0) == FACTORY_POWER_UNKNOWN);
    assert(factory_power_classify(false, true, 9, 3900, 0) == FACTORY_POWER_UNKNOWN);
    assert(factory_power_classify(false, false, 9, 3900, -50) == FACTORY_POWER_UNKNOWN);
    assert(factory_power_classify(false, true, 1, 3900, -50) == FACTORY_POWER_UNKNOWN);
    assert(factory_power_classify(false, true, 9, 2900, -50) == FACTORY_POWER_UNKNOWN);
    factory_key_t key = {0};
    factory_key_sample(&key, true, 100); factory_key_sample(&key, false, 110);
    factory_key_sample(&key, true, 115); factory_key_sample(&key, true, 144);
    assert(!key.down && !key.press_generation && !key.click_generation);
    factory_key_sample(&key, true, 145); assert(key.down && key.press_generation == 1);
    factory_key_sample(&key, false, 200); factory_key_sample(&key, false, 230);
    assert(!key.down && key.click_generation == 1);
    factory_key_sample(&key, true, 300); factory_key_sample(&key, true, 330);
    factory_key_sample(&key, false, 1500); factory_key_sample(&key, false, 1530);
    assert(key.press_generation == 2 && key.click_generation == 1);
    /* A GPIO wake precedes the next debounced key sample. Consume its release. */
    factory_key_sample(&key, true, 2000); factory_key_consume(&key);
    factory_key_sample(&key, true, 2030); assert(key.down && !key.armed);
    factory_key_sample(&key, false, 2100); factory_key_sample(&key, false, 2130);
    assert(key.click_generation == 1 && !key.inhibited);
    factory_key_sample(&key, true, 2200); factory_key_sample(&key, true, 2230);
    factory_key_sample(&key, false, 2300); factory_key_sample(&key, false, 2330);
    assert(key.click_generation == 2);
    /* Consuming an unrelated wake must not discard the next intentional key. */
    factory_key_consume(&key); assert(!key.inhibited);
    /* A short wake pulse is released before it becomes a debounced press. */
    factory_key_sample(&key, true, 2400); factory_key_consume(&key);
    factory_key_sample(&key, false, 2410); factory_key_sample(&key, false, 2440);
    assert(!key.down && !key.inhibited && key.click_generation == 2);
    factory_key_sample(&key, true, 2500); factory_key_sample(&key, true, 2530);
    factory_key_sample(&key, false, 2600); factory_key_sample(&key, false, 2630);
    assert(key.click_generation == 3);
    /* The controller delays a single, consumes context boundaries and detects
     * two releases even when the UI never observed the first snapshot. */
    factory_key_t boot = {0};
    factory_boot_shortcut_t shortcut = {0};
    factory_key_sample(&boot, true, 3000); factory_key_sample(&boot, true, 3030);
    factory_key_sample(&boot, false, 3070); factory_key_sample(&boot, false, 3100);
    assert(factory_boot_shortcut(&shortcut, &boot, 3100, true) == FACTORY_BOOT_NONE);
    assert(factory_boot_shortcut(&shortcut, &boot, 3449, true) == FACTORY_BOOT_NONE);
    assert(factory_boot_shortcut(&shortcut, &boot, 3450, true) == FACTORY_BOOT_SINGLE);
    factory_key_sample(&boot, true, 4000); factory_key_sample(&boot, true, 4030);
    factory_key_sample(&boot, false, 4070); factory_key_sample(&boot, false, 4100);
    assert(factory_boot_shortcut(&shortcut, &boot, 4100, true) == FACTORY_BOOT_NONE);
    factory_key_sample(&boot, true, 4200); factory_key_sample(&boot, true, 4230);
    factory_key_sample(&boot, false, 4270); factory_key_sample(&boot, false, 4300);
    assert(factory_boot_shortcut(&shortcut, &boot, 4300, true) == FACTORY_BOOT_DOUBLE);
    assert(factory_boot_shortcut(&shortcut, &boot, 5000, true) == FACTORY_BOOT_NONE);
    /* Modal/test/wake consumption cannot pair with the next fresh click. */
    factory_key_sample(&boot, true, 5100); factory_key_sample(&boot, true, 5130);
    factory_key_sample(&boot, false, 5170); factory_key_sample(&boot, false, 5200);
    assert(factory_boot_shortcut(&shortcut, &boot, 5200, false) == FACTORY_BOOT_NONE);
    factory_key_sample(&boot, true, 5300); factory_key_sample(&boot, true, 5330);
    factory_key_sample(&boot, false, 5370); factory_key_sample(&boot, false, 5400);
    assert(factory_boot_shortcut(&shortcut, &boot, 5400, true) == FACTORY_BOOT_NONE);
    factory_key_sample(&boot, true, 5500); factory_key_sample(&boot, true, 5530);
    factory_key_sample(&boot, false, 5570); factory_key_sample(&boot, false, 5600);
    assert(factory_boot_shortcut(&shortcut, &boot, 5600, true) == FACTORY_BOOT_DOUBLE);
    (void)factory_boot_shortcut(&shortcut, &boot, 5700, false);
    factory_key_sample(&boot, true, 6000); factory_key_sample(&boot, true, 6030);
    factory_key_sample(&boot, false, 6070); factory_key_sample(&boot, false, 6100);
    factory_key_sample(&boot, true, 6200); factory_key_sample(&boot, true, 6230);
    factory_key_sample(&boot, false, 6270); factory_key_sample(&boot, false, 6300);
    assert(factory_boot_shortcut(&shortcut, &boot, 6400, true) == FACTORY_BOOT_DOUBLE);
    return 0;
}
'''

FENCE_STUBS = r'''
#include "factory_system.h"
#include <assert.h>
#include <stddef.h>
typedef int esp_err_t;
typedef void esp_gsp_esp_lcd_pause_t;
#define ESP_OK 0
static struct {factory_system_state_t state;void *ui;esp_gsp_esp_lcd_pause_t *pause;
 int brightness;esp_err_t brightness_error;} power;
static unsigned pauses,writes,resumes;static int pause_error,write_error,resume_error;
static bool retired;
static void checkpoint_update(uint32_t stage){(void)stage;}
static int esp_gsp_esp_lcd_pause(void *ui,unsigned timeout,void **out){
 assert(ui==(void*)1&&timeout==500&&!*out);++pauses;
 if(pause_error)return pause_error;
 *out=(void*)2;retired=true;return 0;
}
static int bsp_display_brightness_set(unsigned value){
 assert(value<=100&&power.pause==(void*)2&&retired);++writes;return write_error;
}
static int esp_gsp_esp_lcd_resume_paused(void *p,void **ui){
 assert(p==(void*)2&&retired);++resumes;if(resume_error)return resume_error;
 *ui=(void*)1;retired=false;return 0;
}
'''
FENCE_TEST = r'''
int main(void){
 power.ui=(void*)1;power.brightness=-1;power.state.preferences=factory_preferences_default();
 apply_brightness();assert(pauses==1&&writes==1&&resumes==1&&!power.pause&&power.state.effective_brightness==80);
 apply_brightness();assert(writes==1);
 power.pause=(void*)2;retired=true;power.state.preferences.brightness=70;
 apply_brightness();assert(pauses==1&&writes==2&&resumes==1&&power.pause==(void*)2);
 power.pause=NULL;retired=false;power.state.preferences.brightness=60;write_error=-2;
 apply_brightness();assert(power.brightness==70&&power.state.error==-2&&!power.pause);
 write_error=0;apply_brightness();assert(power.brightness==60&&!power.state.error);
 power.state.preferences.brightness=50;pause_error=-3;unsigned old_writes=writes;
 apply_brightness();assert(writes==old_writes&&power.state.error==-3&&!power.pause);
 pause_error=0;apply_brightness();assert(power.brightness==50&&!power.state.error);
 power.state.preferences.brightness=40;resume_error=-4;
 apply_brightness();assert(power.brightness==40&&power.pause&&power.state.error==-4);
 resume_error=0;assert(resume_ui()==0&&!power.pause&&!power.state.error);
 return 0;
}
'''



def main():
    component = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix='factory-system-') as directory:
        root = Path(directory)
        source = root / 'test.c'
        source.write_text(TEST)
        target = root / 'system-contract'
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I' + str(component), *component_includes(), str(source_file('factory_system.c')), str(source), '-o', str(target)], check=True)
        subprocess.run([str(target)], check=True)
        for negative in cases(controls=(True,)):
            policy = (source_file('factory_system.c')).read_text()
            broken = policy.replace('p->eco || value < 10 || value > 100',
                                    'value < 10 || value > 100 || (p->eco && value > 30)')
            assert broken != policy
            (root / 'broken.c').write_text(broken)
            subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-I' + str(component), *component_includes(),
                            str(root / 'broken.c'), str(source), '-o', str(target)], check=True)
            assert subprocess.run([str(target)], capture_output=True).returncode != 0, 'Eco overwrite escaped the restore gate'
            print('PASS negative control rejects eco overwriting the normal brightness')
        production = (source_file('factory_power.c')).read_text()
        fence = extract(production, 'resume_ui') + '\n' + extract(production, 'apply_brightness')
        for negative in cases(False, controls=(True,)):
            body = fence.replace('esp_gsp_esp_lcd_pause(power.ui, 500, &power.pause)', 'ESP_OK') if negative else fence
            source.write_text(FENCE_STUBS + body + FENCE_TEST)
            subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',
                            '-I'+str(component), *component_includes(),str(source_file('factory_system.c')),str(source),'-o',str(target)],check=True)
            result = subprocess.run([str(target)],capture_output=True)
            assert bool(result.returncode) == negative, result.stderr.decode()
    print('System policy: PASS (keys, OLED cap/restore, power admission, brightness transfer fence, retries)')


if __name__ == '__main__':
    main()
