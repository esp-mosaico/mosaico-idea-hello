#!/usr/bin/env python3
"""Prove a right-connector camera only from sensor ACKs that follow its pins."""
import os
from pathlib import Path
from _support import read_backend
import subprocess
import tempfile
from _support import extract_function
from _support import cases

component = Path(__file__).resolve().parents[2]
source = read_backend()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef int esp_err_t;typedef int gpio_num_t;typedef uint32_t TickType_t;typedef void *i2c_master_bus_handle_t;
typedef struct {uint64_t pin_bit_mask;int mode;} gpio_config_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_STATE 0x103
#define GPIO_NUM_48 48
#define GPIO_NUM_53 53
#define GPIO_MODE_OUTPUT 2
#define BSP_SUBBOARD_SLOT_RIGHT 1
#define CAMERA_PORT_RECHECK_MS 2000
#define pdMS_TO_TICKS(t) (t)
#define ESP_LOGW(tag, ...) ((void)(tag))
static const char *TAG="test";
static struct {bool module_mgr_started,camera_port_candidate,camera_port_checked,camera_right_port,camera_closing;
 TickType_t camera_port_check_at;void *camera;} factory_hw_backend;
static TickType_t now;static bool bus_ok=true,configured;static int levels[64],config_error,resets,probes;
/* follow: ACKs only while the right connector holds the sensor awake.
 * fixed: ACKs regardless (IMU, a left camera). unplug_after: follower stops
 * answering after that many awake probes. timeout: bus error address. */
static unsigned follow,fixed,unplug_after=99,awake_acks,timeout;
static gpio_num_t bsp_subboard_map_gpio(int slot,gpio_num_t pin){assert(slot==BSP_SUBBOARD_SLOT_RIGHT);return pin==53?46:pin==48?47:-1;}
static i2c_master_bus_handle_t bsp_subboard_get_i2c_bus(void){return bus_ok?(void*)6:NULL;}
static esp_err_t gpio_set_level(gpio_num_t pin,unsigned level){assert(pin==46||pin==47);levels[pin]=(int)level;return ESP_OK;}
static esp_err_t gpio_config(const gpio_config_t *pins){
 /* Levels are latched first so enabling the outputs cannot glitch RESET. */
 assert(pins->mode==GPIO_MODE_OUTPUT&&pins->pin_bit_mask==((UINT64_C(1)<<46)|(UINT64_C(1)<<47)));
 assert(levels[47]==0&&levels[46]==1);if(config_error)return config_error;configured=true;return ESP_OK;
}
static esp_err_t gpio_reset_pin(gpio_num_t pin){assert(pin==46||pin==47);++resets;configured=false;return ESP_OK;}
static void vTaskDelay(TickType_t ticks){assert(ticks>=20);now+=ticks;}
static TickType_t xTaskGetTickCount(void){return now;}
static esp_err_t i2c_master_probe(i2c_master_bus_handle_t bus,unsigned address,int timeout_ms){
 assert(bus==(void*)6&&timeout_ms==25&&configured);++probes;
 const unsigned bit=address==0x21?1:address==0x30?2:address==0x3c?4:address==0x68?8:0;assert(bit);
 if(timeout&bit)return ESP_ERR_TIMEOUT;
 const bool awake=levels[47]==0&&levels[46]==1;
 bool ack=(fixed&bit)!=0;
 if(follow&bit&&awake){ack=ack||awake_acks<unplug_after;++awake_acks;}
 return ack?ESP_OK:ESP_ERR_NOT_FOUND;
}
static void reset_case(void){follow=fixed=timeout=awake_acks=0;unplug_after=99;bus_ok=true;config_error=0;resets=probes=0;}
'''

TEST = r'''
int main(void){
 /* OV3640 at 0x3c in the right connector, IMU constant at 0x68. */
 follow=4;fixed=8;assert(camera_right_port_probe()&&resets==2&&probes==16&&!configured);
 /* SC101IOT shares 0x68 with a constant device: that address cannot prove. */
 reset_case();follow=8;fixed=8;assert(!camera_right_port_probe()&&resets==2);
 reset_case();follow=8;assert(camera_right_port_probe());
 /* A camera in the left connector does not follow the right pins. */
 reset_case();fixed=4|8;assert(!camera_right_port_probe()&&resets==2);
 reset_case();assert(!camera_right_port_probe()&&resets==2&&probes==4);
 /* One awake answer then an unplug mid-probe is not proof. */
 reset_case();follow=4;unplug_after=1;assert(!camera_right_port_probe());
 reset_case();follow=4;timeout=4;assert(!camera_right_port_probe());
 reset_case();follow=4;config_error=ESP_FAIL;assert(!camera_right_port_probe()&&resets==2&&!probes);
 reset_case();follow=4;bus_ok=false;assert(!camera_right_port_probe()&&!probes&&!resets);

 /* Poll gating: empty right slot, closed camera, running module manager. */
 reset_case();follow=4;factory_hw_backend.module_mgr_started=true;
 factory_hw_camera_port_poll();assert(!probes&&!factory_hw_backend.camera_port_checked);
 factory_hw_backend.camera_port_candidate=true;factory_hw_backend.camera=(void*)1;factory_hw_camera_port_poll();assert(!probes);
 factory_hw_backend.camera=NULL;factory_hw_backend.camera_closing=true;factory_hw_camera_port_poll();assert(!probes);
 factory_hw_backend.camera_closing=false;factory_hw_backend.module_mgr_started=false;factory_hw_camera_port_poll();assert(!probes);
 factory_hw_backend.module_mgr_started=true;factory_hw_camera_port_poll();
 assert(factory_hw_backend.camera_port_checked&&factory_hw_backend.camera_right_port&&probes==16);
 /* A proven wrong port is re-proven only after the recheck interval. */
 factory_hw_camera_port_poll();assert(probes==16);
 now=factory_hw_backend.camera_port_check_at-1;factory_hw_camera_port_poll();assert(probes==16);
 follow=0;fixed=4;now=factory_hw_backend.camera_port_check_at;factory_hw_camera_port_poll();
 assert(factory_hw_backend.camera_port_checked&&!factory_hw_backend.camera_right_port);
 const int settled=probes;now+=10000;factory_hw_camera_port_poll();assert(probes==settled);
 factory_hw_backend.camera_port_checked=false;follow=4;fixed=0;factory_hw_camera_port_poll();assert(factory_hw_backend.camera_right_port&&probes>settled);
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='factory-camera-port-') as directory:
    work=Path(directory)
    functions=function('camera_right_port_probe')+'\n'+function('factory_hw_camera_port_poll')
    assert 'step < 4U' in functions
    for negative in cases(False, controls=(True,)):
        body=functions.replace('step < 4U','step < 2U') if negative else functions
        (work/'test.c').write_text(STUBS+body+TEST);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',
                        str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Camera port: PASS (right RESET/PWDN response over two cycles, constant ACK rejection, mid-probe unplug, '
      'bus/GPIO errors, pin release, poll gating and recheck)')
