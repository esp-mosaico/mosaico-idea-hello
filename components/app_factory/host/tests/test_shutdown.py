#!/usr/bin/env python3
"""Run real shutdown paths with retained handles and transient close failures."""
from pathlib import Path
import os
import subprocess
import tempfile

from _support import controls_enabled, extract_function, read_backend, source_file

WORKER_SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
enum {ESP_OK=0};
#define pdMS_TO_TICKS(ms) (ms)
static struct {bool power_ready;void *idea_sleep_lock,*audio;} factory_hw_backend;
static unsigned pm_calls,input_calls,camera_calls,nand_calls,module_calls,imu_calls,magnetic_calls,activity_calls,delays;
static bool locked,power_stopped,audio_closed,imu_live=true;
static void factory_hw_state_lock(void){assert(!locked);locked=true;}
static void factory_hw_state_unlock(void){assert(locked);locked=false;}
static bool factory_hw_magnetic_stop(void){assert(!power_stopped&&!locked);return ++magnetic_calls>2;}
static bool factory_hw_activity_release_input(bool retain){assert(!retain&&!power_stopped&&!locked);return ++activity_calls>2;}
static void factory_power_stop(void){assert(!factory_hw_backend.power_ready&&!locked&&magnetic_calls==3&&activity_calls==3);power_stopped=true;}
static void vTaskDelay(unsigned ms){assert(ms==50&&!locked&&++delays<20);}
static int esp_pm_lock_delete(void *lock){assert(lock&&power_stopped);return ++pm_calls==1?-1:0;}
static void factory_audio_destroy(void *audio){assert(audio&&pm_calls==2&&!factory_hw_backend.idea_sleep_lock);audio_closed=true;}
/* A partially created sensor may retain cleanup state without a public handle. */
static int bsp_imu_deinit(void){assert(audio_closed);if(++imu_calls<=2)return -1;imu_live=false;return 0;}
static bool factory_hw_interact_close(void){assert(audio_closed&&!imu_live&&imu_calls==3);return ++input_calls>1;}
static bool factory_hw_camera_close(bool canvas){assert(canvas&&input_calls==2);return ++camera_calls>1;}
static int factory_storage_close(void){assert(camera_calls==2);return ++nand_calls<=2?-1:0;}
static bool factory_hw_stop_module_manager(void){assert(nand_calls==0||nand_calls==3);return ++module_calls%2==0;}
'''
WORKER_TEST = r'''
int main(void){
 factory_hw_backend.power_ready=true;
 factory_hw_backend.idea_sleep_lock=(void *)1;factory_hw_backend.audio=(void *)2;
 worker_release_resources(false);
 assert(!factory_hw_backend.power_ready&&!factory_hw_backend.idea_sleep_lock&&!factory_hw_backend.audio);
 assert(pm_calls==2&&input_calls==2&&camera_calls==2&&nand_calls==3&&module_calls==2&&magnetic_calls==3&&activity_calls==3&&delays==12);
 /* Retaining storage skips factory_storage_close() when live Iris file handles exist. */
 factory_hw_backend.power_ready=true;
 factory_hw_backend.idea_sleep_lock=(void *)1;factory_hw_backend.audio=(void *)2;
 pm_calls=input_calls=camera_calls=nand_calls=module_calls=imu_calls=magnetic_calls=activity_calls=delays=0;
 power_stopped=audio_closed=false;imu_live=true;
 worker_release_resources(true);
 assert(nand_calls==0&&module_calls==2&&delays==10);
 puts("PASS worker shutdown retains ownership through PM/IMU/input/camera/NAND/module release failures");
}
'''
POWER_SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef int esp_err_t;
enum {ESP_OK=0,ESP_ERR_INVALID_STATE=259};
#define pdMS_TO_TICKS(ms) (ms)
static struct {struct {int error;} state;void *pause,*gauge;uint64_t sleep_output_mask;bool wake_pads_saved;} power;
static void *key_timer;
static unsigned timer_stops,timer_deletes,wake_calls,resume_calls,gauge_calls,delays,resets;
static const char *esp_err_to_name(int error){(void)error;return "transient";}
static void log_warning(const char *tag,const char *format,...){assert(tag&&format);}
#define ESP_LOGW(...) log_warning(__VA_ARGS__)
static void vTaskDelay(unsigned ms){assert(ms==50&&++delays<20);}
static int esp_timer_stop(void *timer){assert(timer==key_timer&&timer);++timer_stops;return ESP_ERR_INVALID_STATE;}
static int esp_timer_delete(void *timer){assert(timer==key_timer&&timer);return ++timer_deletes==1?-1:0;}
static void save_preferences(void){assert(!key_timer);}
static void disable_wakeup(void){assert(!key_timer);++wake_calls;if(wake_calls==1){power.state.error=-1;return;}power.sleep_output_mask=0;power.wake_pads_saved=false;}
static int resume_ui(void){assert(!power.sleep_output_mask&&!power.wake_pads_saved);if(++resume_calls==1)return -1;power.pause=NULL;return 0;}
static int i2c_master_bus_rm_device(void *gauge){assert(gauge==power.gauge&&gauge&&!power.pause);return ++gauge_calls==1?-1:0;}
static void *checked_memset(void *out,int value,size_t size){
 assert(out==&power&&!key_timer&&!power.pause&&!power.gauge&&!power.sleep_output_mask&&!power.wake_pads_saved);
 ++resets;return memset(out,value,size);
}
#undef memset
#define memset checked_memset
'''
POWER_TEST = r'''
int main(void){
 key_timer=(void *)1;power.pause=(void *)2;power.gauge=(void *)3;
 power.sleep_output_mask=1;power.wake_pads_saved=true;
 factory_power_stop();
 assert(timer_stops==1&&timer_deletes==2&&wake_calls==2&&resume_calls==2&&gauge_calls==2&&delays==4&&resets==1);
 puts("PASS power shutdown retains timer/pause/GPIO/gauge until successful release");
}
'''

backend = read_backend()
worker = extract_function(backend, 'worker')
assert worker.index('const bool retain_storage = factory_hw_usb_nand_shutdown();') < worker.index('worker_release_resources(retain_storage);')
assert worker.index('worker_release_resources(retain_storage);') < worker.rindex('xSemaphoreGive(factory_hw_backend.done)')
power = source_file('factory_power.c').read_text()
programs = (
    ('worker', WORKER_SHIM, extract_function(backend, 'worker_release_resources'), WORKER_TEST,
     (('while (factory_storage_close() != ESP_OK)', 'if (factory_storage_close() != ESP_OK)'),
      ('while (!factory_hw_magnetic_stop())', 'if (!factory_hw_magnetic_stop())'),
      ('while (bsp_imu_deinit() != ESP_OK)', 'if (bsp_imu_deinit() != ESP_OK)'))),
    ('power', POWER_SHIM, extract_function(power, 'stop_retry') + '\n' + extract_function(power, 'factory_power_stop'), POWER_TEST,
     (('while ((err = resume_ui()) != ESP_OK)', 'if ((err = resume_ui()) != ESP_OK)'),)),
)
with tempfile.TemporaryDirectory(prefix='factory-shutdown-') as temporary:
    directory = Path(temporary)
    for name, shim, production, tests, guards in programs:
        for mutation in ([None, *guards] if controls_enabled() else [None]):
            negative = mutation is not None
            body = production.replace(*mutation) if negative else production
            assert not negative or body != production
            source = directory / (name + '.c')
            binary = directory / name
            source.write_text(shim + body + tests)
            subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                            str(source), '-o', str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
            assert (result.returncode != 0) == negative, result.stdout + result.stderr
            if not negative:
                print(result.stdout.strip())
