#!/usr/bin/env python3
"""Run the hardware startup gate and cancellation against blocking host tasks."""
from pathlib import Path
from _support import read_backend
import os
import subprocess
import tempfile
from _support import extract_function
from _support import cases

source = read_backend()


def function(name):
    return extract_function(source, name)


production = '\n'.join(function(name) for name in (
    'worker_wait_for_ui', 'factory_backend_ui_ready', 'factory_backend_stop'))
shim = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
typedef struct {
 pthread_mutex_t lock; pthread_cond_t changed, entered; unsigned count, waiting;
} semaphore_t;
static struct {
 semaphore_t *lock, *ready, *done; void *task, *commands; bool stop;
 struct { uint32_t ui_ready_ms; } state;
} factory_hw_backend;
static pthread_mutex_t state_mutex = PTHREAD_MUTEX_INITIALIZER;
static atomic_uint initialized;
static unsigned deleted;
#define portMAX_DELAY 0xffffffffU
static semaphore_t *semaphore(void) {
 semaphore_t *s=calloc(1,sizeof(*s)); assert(s);
 assert(!pthread_mutex_init(&s->lock,NULL));
 assert(!pthread_cond_init(&s->changed,NULL));
 assert(!pthread_cond_init(&s->entered,NULL)); return s;
}
static void xSemaphoreTake(semaphore_t *s,unsigned timeout) {
 assert(s && timeout==portMAX_DELAY); pthread_mutex_lock(&s->lock);
 ++s->waiting; pthread_cond_broadcast(&s->entered);
 while (!s->count) pthread_cond_wait(&s->changed,&s->lock);
 --s->waiting; --s->count; pthread_mutex_unlock(&s->lock);
}
static void xSemaphoreGive(semaphore_t *s) {
 assert(s); pthread_mutex_lock(&s->lock); s->count=1;
 pthread_cond_broadcast(&s->changed); pthread_mutex_unlock(&s->lock);
}
static void vSemaphoreDelete(semaphore_t *s) {
 assert(s && !s->waiting); pthread_mutex_destroy(&s->lock);
 pthread_cond_destroy(&s->changed); pthread_cond_destroy(&s->entered);
 free(s); ++deleted;
}
static void vQueueDelete(void *queue) { assert(queue==(void *)42); ++deleted; }
static void factory_hw_state_lock(void) { pthread_mutex_lock(&state_mutex); }
static void factory_hw_state_unlock(void) { pthread_mutex_unlock(&state_mutex); }
static int64_t esp_timer_get_time(void) { return 1000000; }
'''
test = r'''
static void *hardware(void *unused) {
 (void)unused;
 if (worker_wait_for_ui()) atomic_fetch_add(&initialized,1);
 xSemaphoreGive(factory_hw_backend.done); return NULL;
}
int main(void) {
 for (unsigned cancel=0;cancel<2;++cancel) {
  factory_hw_backend.lock=semaphore(); factory_hw_backend.ready=semaphore(); factory_hw_backend.done=semaphore();
  factory_hw_backend.task=(void *)1; factory_hw_backend.commands=(void *)42;
  atomic_store(&initialized,0); deleted=0;
  pthread_t thread; assert(!pthread_create(&thread,NULL,hardware,NULL));
  pthread_mutex_lock(&factory_hw_backend.ready->lock);
  while (!factory_hw_backend.ready->waiting)
   pthread_cond_wait(&factory_hw_backend.ready->entered,&factory_hw_backend.ready->lock);
  pthread_mutex_unlock(&factory_hw_backend.ready->lock);
  assert(!atomic_load(&initialized));
  if (!cancel) {
   factory_backend_ui_ready();
   assert(factory_hw_backend.state.ui_ready_ms==1000);
   assert(!pthread_join(thread,NULL)); assert(atomic_load(&initialized)==1);
  }
  factory_backend_stop();
  if (cancel) { assert(!pthread_join(thread,NULL)); assert(!atomic_load(&initialized)); }
  assert(!factory_hw_backend.task && deleted==4);
  factory_backend_stop(); assert(deleted==4);
 }
 puts("Startup gate: PASS (hardware waits for first frame; failed UI cancels and joins without initialization; cleanup once)");
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='factory-startup-gate-') as directory:
    directory = Path(directory)
    for negative in cases(False, controls=(True,)):
        body = production
        if negative:
            # Without cancellation, controller failure leaves the owner stuck.
            start = body.index('void factory_backend_stop(')
            body = body[:start] + body[start:].replace('xSemaphoreGive(factory_hw_backend.ready);', '', 1)
        path, binary = directory / 'gate.c', directory / 'gate'
        path.write_text(shim + body + test)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(path), '-o', str(binary)], check=True)
        try:
            result = subprocess.run([str(binary)], timeout=2, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            assert negative, 'Production startup cancellation blocked'
        else:
            assert not negative and result.returncode == 0, result.stderr
            print(result.stdout.strip())
