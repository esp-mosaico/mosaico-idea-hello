#!/usr/bin/env python3
"""Exercise production sleep returns with pads left in RTC mode by the HAL."""
import os
from pathlib import Path
from _support import source_file, component_includes
import subprocess
import tempfile
from _support import extract_function
from _support import cases

component = Path(__file__).resolve().parents[2]
source = (source_file('factory_power.c')).read_text()


def extract(name):
    return extract_function(source, name)


STUBS = r'''
#include "factory_system.h"
#include <assert.h>
#include <stddef.h>
#include <string.h>
typedef int esp_err_t;
typedef int gpio_num_t;
typedef int gpio_pull_mode_t;
typedef struct {unsigned pu,pd,slp_sel;} gpio_io_config_t;
typedef enum {BSP_BOARD_VARIANT_V1_0,BSP_BOARD_VARIANT_V1_2} bsp_board_variant_t;
static bsp_board_variant_t variant=BSP_BOARD_VARIANT_V1_2;
static int bsp_board_variant_get(bsp_board_variant_t *out){*out=variant;return 0;}
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 259
#define ESP_ERR_SLEEP_REJECT ESP_ERR_INVALID_STATE
#define CONFIG_PM_POWER_DOWN_CPU_IN_LIGHT_SLEEP 0
#define ESP_PD_DOMAIN_CNNT 1
#define ESP_PD_OPTION_ON 1
#define ESP_PD_OPTION_OFF 0
#define GPIO_MODE_INPUT 1
#define GPIO_PULLUP_ONLY 1
#define GPIO_PULLDOWN_ONLY 2
#define GPIO_PULLUP_PULLDOWN 3
#define GPIO_FLOATING 0
#define GPIO_INTR_LOW_LEVEL 0
#define BSP_BUTTON_AI_GPIO 7
#define BSP_BUTTON_BOOT_GPIO 61
#define BSP_LCD_TOUCH_INT 6
#define BSP_SENSOR_INT 2
#define BSP_POWER_VCC_3V3_CTRL 60
#define BSP_POWER_SWITCH_GPIO 57
#define BSP_LCD_RST_V1_0 42
#define BSP_LCD_RST_V1_2 44
#define BSP_LCD_CS 50
#define BSP_POWER_CODEC_3V3_CTRL_V1_0 56
#define ESP_SLEEP_WAKEUP_EXT1 2
#define ESP_SLEEP_WAKEUP_GPIO 3
#define ESP_SLEEP_WAKEUP_TIMER 4
#define ESP_SLEEP_WAKEUP_USB 5
#define ESP_EXT1_WAKEUP_ANY_LOW 0
#define ESP_EXT1_WAKEUP_ANY_HIGH 1
#define BMI2_OK 0
#define BMI2_ANY_MOT_INT_MASK 1
#define WAKE_AI (1ULL<<7)
#define WAKE_TOUCH (1ULL<<6)
#define WAKE_IMU (1ULL<<2)
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define portENTER_CRITICAL(m) ((void)0)
#define portEXIT_CRITICAL(m) ((void)0)
static factory_key_t physical_keys[FACTORY_KEY_COUNT];
static bool key_sampling_paused;
static int key_timer=1;
static const gpio_num_t wake_pads[]={7,6};
static struct {
 factory_system_state_t state; factory_usb_state_t usb; void *ui,*pause;
 bool dirty,wake_enabled,sleep_request_done,wake_pads_saved,cnnt_held,cpu_retention_ready,sleep_frame_started,usb_phy_suspended;
 gpio_io_config_t wake_pad_config[2];
 uint64_t save_at,power_at,entered_at,redraw_at,pause_after,slept_us;
 uint64_t sleep_output_mask,sleep_output_selected;
} power;
static uint64_t clock_ms;
static bool rtc[64],hold[64],rtc_pull[64];
static gpio_io_config_t config[64];
static int levels[64],rtc_reads,sleep_error,restore_error,output_fail_pin=-1;
static unsigned sleeps,causes,retention_calls;
static int cnnt_refs;
static unsigned phy_changes;
static bool usb_armed,phy_suspended,input_usb,charger_only,plug_on_timer,spurious_usb,quiet_gauge;
static uint64_t wake_status;
static void checkpoint_update(uint32_t stage){(void)stage;}
static uint64_t now_ms(void){return clock_ms;}
static int64_t esp_timer_get_time(void){return (int64_t)clock_ms*1000;}
#define pdMS_TO_TICKS(ms) (ms)
static void vTaskDelay(unsigned ms){clock_ms+=ms;}
#define RTC_GPIO_MODE_INPUT_ONLY 1
static int rtc_gpio_init(int pin){assert(key_sampling_paused);rtc[pin]=true;return 0;}
static int rtc_gpio_set_direction(int pin,int mode){assert(rtc[pin]&&mode==RTC_GPIO_MODE_INPUT_ONLY);return 0;}
static int rtc_gpio_pullup_en(int pin){assert(rtc[pin]);rtc_pull[pin]=true;return 0;}
static int rtc_gpio_pulldown_dis(int pin){assert(rtc_pull[pin]);return 0;}
static int gpio_get_level(int pin){if(rtc[pin]){++rtc_reads;return 0;}return levels[pin];}
static int gpio_get_io_config(int pin,gpio_io_config_t *out){assert(!rtc[pin]);if(pin==output_fail_pin)return 7;*out=config[pin];return 0;}
static int gpio_sleep_sel_en(int pin){config[pin].slp_sel=1;return 0;}
static int gpio_sleep_sel_dis(int pin){config[pin].slp_sel=0;return 0;}
static int rtc_gpio_hold_dis(int pin){hold[pin]=false;return restore_error;}
static int rtc_gpio_deinit(int pin){assert(!hold[pin]);rtc[pin]=false;rtc_pull[pin]=false;config[pin]=(gpio_io_config_t){0};return 0;}
static int gpio_set_direction(int pin,int mode){assert(mode==GPIO_MODE_INPUT&&!rtc[pin]);return 0;}
static int gpio_set_pull_mode(int pin,int mode){config[pin].pu=mode&1;config[pin].pd=(mode>>1)&1;return 0;}
static int esp_sleep_disable_ext1_wakeup_io(uint64_t mask){assert(mask==(WAKE_AI|WAKE_TOUCH));return 0;}
static int gpio_wakeup_disable(int pin){assert(pin==61);return 0;}
static int esp_sleep_disable_wakeup_source(int kind){(void)kind;return 0;}
static int esp_sleep_enable_ext1_wakeup_io(uint64_t pins,int mode){(void)pins;(void)mode;return 0;}
static int gpio_wakeup_enable(int pin,int mode){assert(pin==61&&mode==GPIO_INTR_LOW_LEVEL);return 0;}
static int esp_sleep_enable_gpio_wakeup(void){return 0;}
static int esp_sleep_enable_usb_wakeup(void){assert(cnnt_refs==1);usb_armed=true;return 0;}
static int esp_sleep_disable_usb_wakeup(void){usb_armed=false;return 0;}
static int esp_sleep_pd_config(int domain,int option){assert(domain==ESP_PD_DOMAIN_CNNT);cnnt_refs+=option?1:-1;assert(cnnt_refs>=0&&cnnt_refs<=1);return 0;}
static int esp_sleep_cpu_retention_init(void){++retention_calls;assert(retention_calls==1);return 0;}
static void usb_phy_clear_otg_wakeup_status(void){}
static void usb_phy_set_otg_suspend_state(bool suspended){assert(phy_suspended!=suspended);++phy_changes;phy_suspended=suspended;}
static int esp_sleep_enable_timer_wakeup(uint64_t us){assert(us==1000000);return 0;}
static unsigned esp_sleep_get_wakeup_causes(void){return causes;}
static uint64_t esp_sleep_get_ext1_wakeup_status(void){return wake_status;}
static void key_poll(void *ctx);
static int esp_light_sleep_start(void){
 /* IDF applies high-impedance sleep configuration to every selected GPIO.
  * The OLED must retain power, reset and deselect throughout actual sleep. */
 assert(!config[60].slp_sel&&!config[57].slp_sel&&!config[44].slp_sel&&!config[50].slp_sel);
 ++sleeps;assert(retention_calls==CONFIG_PM_POWER_DOWN_CPU_IN_LIGHT_SLEEP&&cnnt_refs==0&&!usb_armed&&!phy_suspended&&rtc_pull[7]&&rtc_pull[6]);
 if(((causes&(1U<<ESP_SLEEP_WAKEUP_USB))&&!spurious_usb)||plug_on_timer){input_usb=true;plug_on_timer=false;}
 for(unsigned i=0;i<2;++i){rtc[wake_pads[i]]=true;hold[wake_pads[i]]=true;}
 key_poll(NULL); /* A pending timer callback runs before pad restoration. */
 clock_ms+=sleep_error?1:1000;
 return sleep_error;
}
static int esp_gsp_esp_lcd_pause(void *ui,unsigned timeout,void **token){
 assert(ui==(void*)1&&timeout==1500&&!*token);*token=(void*)2;return 0;
}
static int resume_ui(void){power.pause=NULL;return 0;}
static bool sticky_mounted;
static bool tud_mounted(void){return input_usb||sticky_mounted;}
static bool tud_suspended(void){return !input_usb;}
static bool gauge_word(uint8_t reg,uint16_t *word){
 *word=reg==0x08?4100:reg==0x0A?(8U|(input_usb||charger_only||quiet_gauge?0U:1U)):(uint16_t)(input_usb||charger_only?100:quiet_gauge?0:-120);return true;
}
static void save_preferences(void){power.dirty=false;}
static void apply_brightness(void){power.state.effective_brightness=factory_effective_brightness(&power.state.preferences,power.state.sleeping);}
'''
TEST = r'''
static void digital(void){
 for(unsigned i=0;i<2;++i)assert(!rtc[wake_pads[i]]&&!hold[wake_pads[i]]);
 assert(config[7].pu&&!config[7].pd&&!config[6].pu&&!config[6].pd&&!config[2].pu&&config[2].pd);
 assert(!rtc_reads&&!key_sampling_paused );
 assert(!power.sleep_output_mask&&config[60].slp_sel&&config[57].slp_sel&&config[44].slp_sel&&config[50].slp_sel);
}
static void enter(factory_system_state_t *state){
 input_usb=false;factory_power_poll(state,false,true);factory_power_poll(state,true,true);
 clock_ms+=1600;factory_power_poll(state,true,true); /* Sparse UI frame before pause. */
 clock_ms+=200;factory_power_poll(state,true,true);
}
static void click_ai(void){
 levels[7]=0;clock_ms+=20;key_poll(NULL);clock_ms+=40;key_poll(NULL);
 levels[7]=1;clock_ms+=20;key_poll(NULL);clock_ms+=40;key_poll(NULL);
}
int main(void){
 /* A cable inserted just after a poll gets its warning within 800 ms of
  * charging-current evidence; the host and USB data icon remain separate. */
 poll_source(clock_ms);assert(power.state.source==FACTORY_POWER_BATTERY);
 const uint64_t inserted_at=clock_ms;charger_only=true;
 do{clock_ms+=20;poll_source(clock_ms);}while(!power.state.usb_power_only_generation&&clock_ms-inserted_at<900);
 assert(clock_ms-inserted_at<=800&&power.state.usb_power_only_generation==1&&!power.state.usb_connected);
 charger_only=false;memset(&power,0,sizeof(power));
 power.ui=(void*)1;power.state.preferences=factory_preferences_default();
 for(unsigned pin=0;pin<64U;++pin)config[pin].slp_sel=1;
 /* Both board revisions, pre-existing active selections, partial rollback. */
 assert(prepare_sleep_outputs()==0);
 assert(!config[44].slp_sel&&config[42].slp_sel&&config[56].slp_sel);
 assert(restore_sleep_outputs()==0);
 variant=BSP_BOARD_VARIANT_V1_0;config[56].slp_sel=0;
 assert(prepare_sleep_outputs()==0);
 assert(!config[42].slp_sel&&config[44].slp_sel&&!config[56].slp_sel);
 assert(restore_sleep_outputs()==0&&config[42].slp_sel&&!config[56].slp_sel);
 variant=BSP_BOARD_VARIANT_V1_2;output_fail_pin=50;
 assert(prepare_sleep_outputs()==7&&!power.sleep_output_mask);
 assert(config[60].slp_sel&&config[57].slp_sel&&config[44].slp_sel);
 output_fail_pin=-1;
 levels[7]=levels[6]=levels[61]=1;config[7].pu=1;config[2].pd=1;
 factory_system_state_t state;
 /* USB suspend is the unplug indication when VBUS is forced valid. */
 input_usb=true;poll_source(clock_ms);assert(power.state.usb_connected);
 unsigned usb_generation=power.state.usb_generation;
 input_usb=false;sticky_mounted=true;clock_ms+=1001;poll_source(clock_ms);
 assert(!power.state.usb_connected&&power.state.source==FACTORY_POWER_BATTERY);
 assert(power.state.usb_generation==usb_generation+1&&power.state.usb_link==3);
 const uint64_t pins[]={WAKE_AI,WAKE_TOUCH,0};
 for(unsigned round=0;round<6;++round){
  unsigned changes=phy_changes;
  causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);digital();
  assert(!phy_suspended&&!power.usb_phy_suspended&&phy_changes==changes);
  assert(state.sleeping&&state.sleep_entries==1&&state.light_sleep_ms==1000);
  factory_power_wake(FACTORY_WAKE_IMU);factory_power_wake(FACTORY_WAKE_NONE);
  assert(power.state.sleeping&&power.state.wake_reason==FACTORY_WAKE_NONE);
  clock_ms+=200;factory_power_poll(&state,true,true);digital();
  assert(state.sleeping&&state.sleep_entries==2);
  assert(!phy_suspended&&phy_changes==changes);
  causes=1U<<(round%3==2?ESP_SLEEP_WAKEUP_TIMER:ESP_SLEEP_WAKEUP_EXT1);wake_status=pins[round%3];
  if(round%3==2)plug_on_timer=true;
  levels[7]=wake_status==WAKE_AI?0:1;
  clock_ms+=20;factory_power_poll(&state,true,true);digital();
  if(round%3==1){
   assert(state.sleeping&&state.wake_generation==round&&!power.pause);
   factory_power_wake(FACTORY_WAKE_TOUCH); /* Confirmed click from GSP owner. */
   factory_power_poll(&state,true,true);
  }
  if(round%3==2){clock_ms+=20;factory_power_poll(&state,true,true);}
  assert(!state.sleeping&&state.sleep_entries==3&&state.wake_generation==round+1);
  assert(cnnt_refs==0&&!usb_armed&&!state.usb_wake_native);
  assert(!phy_suspended&&!power.usb_phy_suspended);
  assert(state.wake_reason==(round%3==0?FACTORY_WAKE_AI:round%3==1?FACTORY_WAKE_TOUCH:FACTORY_WAKE_USB));
  unsigned clicks=physical_keys[0].click_generation;
  levels[7]=1;clock_ms+=10;key_poll(NULL);clock_ms+=40;key_poll(NULL);
  assert(!physical_keys[0].inhibited&&physical_keys[0].click_generation==clicks);
  click_ai();assert(physical_keys[0].click_generation==clicks+1);
 }
 /* RTC IRQ without a physical AI level must not leave the sleep UI. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);levels[7]=1;
 causes=1U<<ESP_SLEEP_WAKEUP_EXT1;wake_status=WAKE_AI;
 clock_ms+=200;factory_power_poll(&state,true,true);digital();
 assert(state.sleeping&&state.wake_reason==FACTORY_WAKE_NONE&&power.state.ignored_wakes==1);
 factory_power_wake(FACTORY_WAKE_TOUCH);
 /* A touch-release IRQ gives its owner a polling slot, without auto-wake. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);
 causes=1U<<ESP_SLEEP_WAKEUP_EXT1;wake_status=WAKE_TOUCH;
 clock_ms+=200;factory_power_poll(&state,true,true);digital();
 assert(state.sleeping&&state.wake_reason==FACTORY_WAKE_NONE&&!power.pause);
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;clock_ms+=250;factory_power_poll(&state,true,true);
 assert(state.sleeping);factory_power_wake(FACTORY_WAKE_TOUCH);
 /* A PHY IRQ without a host or charging current is also not USB insertion. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);spurious_usb=true;
 causes=1U<<ESP_SLEEP_WAKEUP_USB;clock_ms+=200;factory_power_poll(&state,true,true);digital();
 assert(state.sleeping&&!state.usb_wake_native&&power.state.ignored_wakes==1);
 spurious_usb=false;factory_power_wake(FACTORY_WAKE_TOUCH);
 /* Low/zero battery current must not fabricate a USB connection. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);quiet_gauge=true;
 clock_ms+=1001;factory_power_poll(&state,true,true);
 assert(state.sleeping&&!state.usb_connected&&state.source==FACTORY_POWER_BATTERY);
 quiet_gauge=false;factory_power_wake(FACTORY_WAKE_TOUCH);
 /* A charge-only insertion wakes the UI without lighting the USB data icon. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);charger_only=true;
 clock_ms+=1001;factory_power_poll(&state,true,true);
 assert(!state.sleeping&&state.wake_reason==FACTORY_WAKE_USB&&!state.usb_connected);
 assert(state.source==FACTORY_POWER_USB&&state.usb_power_only);
 charger_only=false;
 /* A requested sleep screen remains cancellable while hardware is busy. */
 factory_power_poll(&state,false,false);input_usb=false;
 unsigned before=sleeps;
 factory_power_poll(&state,true,false);clock_ms+=2000;
 factory_power_poll(&state,true,false);
 assert(state.sleeping&&state.sleep_mode==FACTORY_SLEEP_PREPARING&&sleeps==before);
 factory_power_wake(FACTORY_WAKE_TOUCH);
 assert(!power.state.sleeping&&power.state.wake_reason==FACTORY_WAKE_TOUCH);
 factory_power_poll(&state,false,false);
 factory_power_poll(&state,true,false);
 clock_ms+=1000;levels[7]=0;key_poll(NULL);clock_ms+=40;key_poll(NULL);
 factory_power_poll(&state,true,false);
 assert(!state.sleeping&&state.wake_reason==FACTORY_WAKE_AI&&sleeps==before);
 levels[7]=1;clock_ms+=40;key_poll(NULL);clock_ms+=40;key_poll(NULL);
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;sleep_error=ESP_ERR_SLEEP_REJECT;enter(&state);digital();
 assert(!state.sleep_error_stage&&!state.error&&state.sleep_rejects==1&&!state.sleep_entries&&!state.light_sleep_ms);
 sleep_error=0;causes=1U<<ESP_SLEEP_WAKEUP_TIMER;clock_ms+=200;factory_power_poll(&state,true,true);digital();
 assert(state.sleeping&&state.sleep_rejects==1&&state.sleep_entries==1);
 factory_power_wake(FACTORY_WAKE_TOUCH);
 sleep_error=-1;enter(&state);digital();
 assert(state.sleep_error_stage==7&&state.error==-1&&!state.sleep_entries&&!state.light_sleep_ms);
 factory_power_wake(FACTORY_WAKE_AI);clock_ms+=40;key_poll(NULL);
 unsigned clicks=physical_keys[0].click_generation;click_ai();assert(physical_keys[0].click_generation==clicks+1);
 sleep_error=0;causes=1U<<ESP_SLEEP_WAKEUP_TIMER;enter(&state);digital();
 assert(state.sleeping&&!state.error&&!state.sleep_error_stage&&state.sleep_entries==1);
 factory_power_wake(FACTORY_WAKE_TOUCH);
 /* USB insertion caught by the periodic check is not a native USB IRQ. */
 causes=1U<<ESP_SLEEP_WAKEUP_TIMER;plug_on_timer=true;enter(&state);digital();
 clock_ms+=20;factory_power_poll(&state,true,true);assert(!state.sleeping&&state.wake_reason==FACTORY_WAKE_USB&&!state.usb_wake_native);
 restore_error=ESP_ERR_INVALID_STATE;enter(&state);
 assert(state.sleep_error_stage==8&&state.sleep_entries==1&&state.light_sleep_ms==1000);
 assert(sleeps>=21);
 return 0;
}
'''

functions = '\n'.join(extract(name) for name in (
    'restore_sleep_outputs', 'prepare_sleep_outputs', 'key_poll', 'save_wakeup_pads', 'restore_wakeup_pads', 'prepare_wakeup_pulls', 'factory_power_read_keys',
    'poll_source', 'set_usb_phy_suspended', 'disable_wakeup', 'factory_power_wake', 'factory_power_poll'))
with tempfile.TemporaryDirectory(prefix='factory-sleep-') as directory:
    work = Path(directory)
    for negative in cases(0, controls=(1, 2, 3, 4, 5, 6, 7,)):
        body = functions
        if negative == 1:
            body = body.replace('const esp_err_t restore_err = restore_wakeup_pads();', 'const esp_err_t restore_err = ESP_OK;')
        elif negative == 2:
            body = body.replace('if (!key_sampling_paused)', 'if (true)')
        elif negative == 3:
            body = body.replace('const bool usb = mounted && !suspended;', 'const bool usb = mounted;')
        elif negative == 4:
            body = body.replace('err = prepare_wakeup_pulls();', 'err = ESP_OK;')
        elif negative == 6:
            body = body.replace('err = esp_light_sleep_start();', 'set_usb_phy_suspended(true); err = esp_light_sleep_start();')
        elif negative == 7:
            body = body.replace('err = prepare_sleep_outputs();', 'err = ESP_OK;')
        policy = (source_file('factory_system.c')).read_text()
        if negative == 5:
            policy = policy.replace('if (current_ma > 2)', 'if (current_ma > 2 || (!(flags & 1U) && current_ma >= 0))')
        (work/'policy.c').write_text(policy)
        (work/'test.c').write_text(STUBS+body+TEST)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-unused-function', '-I'+str(component), *component_includes(), str(work/'policy.c'),
                        str(work/'test.c'), '-o', str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True)
        assert bool(result.returncode)==bool(negative), result.stderr.decode()
print('Sleep lifecycle: PASS (six cycles, AI/touch/USB wakes, configured CPU mode, no native USB/PHY mutation on battery, timer returns, both board revisions, OLED/rail sleep IO retention and rollback, RTC HOLD/mux/pulls, short wake pulse, rejection/retry)')
