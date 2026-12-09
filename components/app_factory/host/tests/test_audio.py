#!/usr/bin/env python3
"""Exercise the production audio worker against deterministic codec/heap stubs."""
from pathlib import Path
from _support import source_file, component_includes
import os
import subprocess
import tempfile
from _support import controls_enabled

HEADER = r'''
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef void *esp_codec_dev_handle_t;
typedef struct { int sample_rate, bits_per_sample, channel, channel_mask; } esp_codec_dev_sample_info_t;
#define ESP_CODEC_DEV_OK 0
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_SPIRAM 4
#define ESP_LOGW(tag, ...) ((void)(tag))
void *heap_caps_calloc(size_t, size_t, unsigned);
void *heap_caps_malloc(size_t, unsigned);
void heap_caps_free(void *);
esp_codec_dev_handle_t bsp_audio_codec_speaker_init(void);
esp_codec_dev_handle_t bsp_audio_codec_microphone_init(void);
int esp_codec_dev_open(void *, esp_codec_dev_sample_info_t *);
int esp_codec_dev_close(void *);
int esp_codec_dev_set_out_mute(void *, bool);
int esp_codec_dev_set_out_vol(void *, int);
int esp_codec_dev_set_in_gain(void *, float);
int esp_codec_dev_read(void *, void *, int);
int esp_codec_dev_write(void *, void *, int);
'''
TEST = r'''
#include "stub.h"
#include "factory_audio.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
static bool fail_alloc, fail_init, fail_open, fail_io, fail_config, fail_close;
static bool opened;
static int allocations, closes, writes, samples_written, largest_sample;
static int16_t *recording;
static uint64_t checksum;
void *heap_caps_calloc(size_t n,size_t size,unsigned caps) {
    assert(caps & MALLOC_CAP_INTERNAL); if(fail_alloc)return NULL;
    void *p=calloc(n,size); if(p)++allocations;return p;
}
void *heap_caps_malloc(size_t size,unsigned caps) {
    assert(size==96000 && (caps & MALLOC_CAP_SPIRAM));if(fail_alloc)return NULL;
    recording=malloc(size);if(recording)++allocations;return recording;
}
void heap_caps_free(void *p) {
    assert(p);if(p==recording){for(int i=0;i<48000;i++)assert(recording[i]==0);recording=NULL;}
    --allocations;free(p);
}
void *bsp_audio_codec_speaker_init(void){return fail_init?NULL:(void*)1;}
void *bsp_audio_codec_microphone_init(void){return fail_init?NULL:(void*)2;}
int esp_codec_dev_open(void *h,esp_codec_dev_sample_info_t *f){
    assert(h && !opened && f->sample_rate==16000 && f->bits_per_sample==16 && f->channel==1);
    /* Production open can acquire I2S before codec setup reports failure. */
    opened=true;if(fail_open)return -1;return 0;
}
int esp_codec_dev_close(void *h){assert(h && opened);opened=false;++closes;return fail_close?-1:0;}
static bool last_mute;
int esp_codec_dev_set_out_mute(void *h,bool mute){assert(h==(void*)1 && opened);last_mute=mute;return 0;}
static int last_volume;
int esp_codec_dev_set_out_vol(void *h,int v){assert(h==(void*)1 && (v>=0 && v<=95));last_volume=v;return fail_config?-1:0;}
int esp_codec_dev_set_in_gain(void *h,float gain){assert(h==(void*)2 && gain==24.0f);return fail_config?-1:0;}
int esp_codec_dev_read(void *h,void *data,int size){
    assert(h==(void*)2 && size>0 && size<=640);if(fail_io)return -1;
    int16_t *p=data;for(int i=0;i<size/2;i++)p[i]=(i%2)?-32768:1234;return 0;
}
int esp_codec_dev_write(void *h,void *data,int size){
    assert(h==(void*)1 && size>0 && size<=640);if(fail_io)return -1;
    int16_t *p=data;++writes;samples_written+=size/2;
    for(int i=0;i<size/2;i++){int value=p[i]<0?-(int)p[i]:p[i];if(value>largest_sample)largest_sample=value;checksum=checksum*33+(uint16_t)p[i];p[i]=0;}
    return 0; /* Simulate software volume mutating its input. */
}
static void complete(factory_audio_t *a){
    for(int i=0;i<200 && factory_audio_state(a)->operation;i++)factory_audio_tick(a);
    assert(factory_audio_state(a)->operation==FACTORY_AUDIO_IDLE && !opened);
}
int main(void){
    fail_alloc=true;assert(!factory_audio_create());fail_alloc=false;
    factory_audio_t *a=factory_audio_create();assert(a && allocations==1);
    factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);assert(!factory_audio_state(a)->operation);
    factory_audio_request(a,FACTORY_AUDIO_TONE);factory_audio_request(a,FACTORY_AUDIO_RECORD);
    assert(factory_audio_state(a)->operation==FACTORY_AUDIO_TONE);complete(a);
    assert(last_volume==95 && writes==63 && samples_written==20000 && largest_sample>20000 && largest_sample<=24000);
    assert(factory_audio_state(a)->last_operation==FACTORY_AUDIO_TONE && !factory_audio_state(a)->error);
    fail_alloc=true;factory_audio_request(a,FACTORY_AUDIO_RECORD);assert(factory_audio_state(a)->error==FACTORY_AUDIO_MEMORY_ERROR);fail_alloc=false;
    fail_init=true;factory_audio_request(a,FACTORY_AUDIO_TONE);assert(factory_audio_state(a)->error==FACTORY_AUDIO_SETUP_ERROR);fail_init=false;
    int previous=closes;fail_open=true;factory_audio_request(a,FACTORY_AUDIO_TONE);assert(closes==previous+1 && !opened);fail_open=false;
    fail_config=true;factory_audio_request(a,FACTORY_AUDIO_RECORD);assert(factory_audio_state(a)->error==FACTORY_AUDIO_SETUP_ERROR && !opened);fail_config=false;
    fail_io=true;factory_audio_request(a,FACTORY_AUDIO_RECORD);complete(a);assert(factory_audio_state(a)->error==FACTORY_AUDIO_IO_ERROR && !factory_audio_state(a)->recorded);fail_io=false;
    /* Stopping during microphone warmup must not expose stale PCM. */
    factory_audio_request(a,FACTORY_AUDIO_RECORD);factory_audio_tick(a);
    factory_audio_cancel(a);assert(!factory_audio_state(a)->recorded && !opened);
    factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);assert(!factory_audio_state(a)->operation);
    factory_audio_request(a,FACTORY_AUDIO_RECORD);for(int i=0;i<4;i++)factory_audio_tick(a);assert(factory_audio_state(a)->level==100);
    factory_audio_cancel(a);assert(factory_audio_state(a)->recorded && !opened);
    assert(factory_audio_state(a)->last_operation==FACTORY_AUDIO_RECORD && factory_audio_state(a)->progress==1);
    writes=0;samples_written=0;checksum=0;
    factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);complete(a);
    assert(writes==8 && samples_written==640+1920);uint64_t partial=checksum;
    checksum=0;factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);complete(a);assert(checksum==partial);
    factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);factory_audio_tick(a);factory_audio_cancel(a);
    assert(factory_audio_state(a)->recorded && !opened);
    factory_audio_cancel(a);assert(factory_audio_state(a)->recorded);
    factory_audio_request(a,FACTORY_AUDIO_RECORD);for(int i=0;i<4;i++)factory_audio_tick(a);
    fail_close=true;factory_audio_cancel(a);
    assert(!factory_audio_state(a)->recorded && factory_audio_state(a)->error==FACTORY_AUDIO_IO_ERROR);fail_close=false;
    factory_audio_request(a,FACTORY_AUDIO_RECORD);complete(a);assert(factory_audio_state(a)->recorded && factory_audio_state(a)->progress==100);
    assert(recording[0]==1234 && recording[1]==-32768);
    checksum=0;writes=0;samples_written=0;factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);
    assert(last_volume==90);
    for(int i=0;i<150;i++)factory_audio_tick(a);
    assert(opened && writes==150 && samples_written==48000);
    for(int i=0;i<5;i++)factory_audio_tick(a);
    assert(opened && factory_audio_state(a)->operation==FACTORY_AUDIO_PLAYBACK);
    complete(a);assert(writes==156 && samples_written==49920);uint64_t first=checksum;
    checksum=0;factory_audio_request(a,FACTORY_AUDIO_PLAYBACK);complete(a);assert(checksum==first && recording[0]==1234);
    factory_audio_request(a,FACTORY_AUDIO_RECORD);fail_close=true;complete(a);assert(!factory_audio_state(a)->recorded && factory_audio_state(a)->error==FACTORY_AUDIO_IO_ERROR);fail_close=false;
    factory_audio_set_volume(a,50);factory_audio_request(a,FACTORY_AUDIO_TONE);assert(last_volume==47 && !last_mute);complete(a);
    factory_audio_set_volume(a,0);factory_audio_request(a,FACTORY_AUDIO_TONE);assert(last_volume==0 && last_mute);complete(a);
    factory_audio_set_volume(a,100);factory_audio_request(a,FACTORY_AUDIO_TONE);assert(last_volume==95 && !last_mute);factory_audio_destroy(a);assert(!opened && allocations==0);
    return 0;
}
'''

def main():
    component = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix='factory-audio-') as directory:
        root = Path(directory)
        (root / 'bsp').mkdir()
        (root / 'stub.h').write_text(HEADER)
        for name in ['bsp/esp_mosaico.h', 'esp_codec_dev.h', 'esp_heap_caps.h', 'esp_log.h']:
            (root / name).write_text('#include "stub.h"\n')
        (root / 'test.c').write_text(TEST)
        target = root / 'audio-contract'
        command = [os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I'+str(root), '-I'+str(component), *component_includes(), str(source_file('factory_audio.c')), str(root / 'test.c'), '-o', str(target)]
        subprocess.run(command, check=True)
        subprocess.run([str(target)], check=True)
        if controls_enabled():
            original=(source_file('factory_audio.c')).read_text()
            anchor='    finish(audio, FACTORY_AUDIO_OK);\n}\n\nvoid factory_audio_destroy'
            broken=original.replace(anchor, '    finish(audio, FACTORY_AUDIO_OK);\n    audio->state.recorded = false;\n}\n\nvoid factory_audio_destroy')
            assert broken!=original
            (root / 'broken.c').write_text(broken)
            command[command.index(str(source_file('factory_audio.c')))]=str(root / 'broken.c')
            subprocess.run(command, check=True)
            assert subprocess.run([str(target)], capture_output=True).returncode!=0, 'Discarding partial PCM escaped the audio gate'
            print('PASS negative control rejects discarding a stopped recording')
            broken=original.replace('    audio->opened = true;\n    if (esp_codec_dev_open', '    if (esp_codec_dev_open', 1)
            broken=broken.replace('    int result;\n', '    audio->opened = true;\n    int result;\n', 1)
            assert broken!=original
            (root / 'broken.c').write_text(broken)
            subprocess.run(command, check=True)
            assert subprocess.run([str(target)], capture_output=True).returncode!=0, 'Leaking a partially opened codec escaped the audio gate'
            print('PASS negative control rejects abandoning a partially opened codec')
    print('Audio contract: PASS (tone, full/partial capture, warmup stop, exact partial replay and drain, replay integrity, cancel/deinit, allocation/setup/I/O/close errors)')

if __name__ == '__main__':
    main()
