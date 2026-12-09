// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include <string.h>
#include "esp_log.h"
#include "factory_power.h"
#include "factory_storage.h"
#include "factory_locale.h"


static void idea_progress(const factory_idea_state_t *state, void *ctx)
{
    (void)ctx;
    factory_key_t keys[FACTORY_KEY_COUNT];
    factory_power_read_keys(keys);
    factory_hw_state_lock();
    const bool phase_changed = factory_hw_backend.state.idea.phase != state->phase;
    factory_hw_backend.state.idea = *state;
    /* Admission stays closed until NAND is unmounted and page ownership is
     * restored. Publish completion only from the outer worker operation. */
    factory_hw_backend.state.idea.busy = true;
    memcpy(factory_hw_backend.state.system.keys, keys, sizeof(keys));
    if (!state->busy) factory_hw_backend.state.idea.phase = FACTORY_IDEA_COMMITTING;
    factory_hw_state_unlock();
    if (phase_changed) {
        ESP_LOGI(TAG, "IDEA save phase=%u elapsed_ms=%lu", (unsigned)state->phase,
                 (unsigned long)((xTaskGetTickCount() - factory_hw_backend.idea_admitted_at) * portTICK_PERIOD_MS));
    }
}

void factory_hw_idea_check_startup(void)
{
    const factory_idea_io_t *io = factory_idea_device_io();
    factory_idea_record_t record = {0};
    factory_idea_state_t state = {.checked = true};
    if (io->load_record(io->ctx, &record) == ESP_OK) {
        if (factory_storage_mount() == ESP_OK) (void)factory_idea_check(io, NAND_ROOT "/ideas", &state);
        factory_hw_backend.idea_cleanup_pending = factory_storage_close() != ESP_OK;
    }
    factory_hw_state_lock();
    factory_hw_backend.state.idea = state;
    factory_hw_state_unlock();
}

void factory_hw_idea_save_worker(void)
{
    factory_hw_state_lock();
    const factory_page_t page = factory_hw_backend.state.page;
    factory_idea_state_t state = factory_hw_backend.state.idea;
    factory_hw_state_unlock();
    const uint32_t generation = state.generation;
    esp_err_t err = ESP_OK;
    /* factory_hw_transition_page already retries fences/teardown without releasing DMA
     * prematurely. Reuse it instead of opening a second NAND owner. */
    factory_hw_transition_page(FACTORY_PAGE_SETTINGS);
    if (factory_hw_backend.active_page != FACTORY_PAGE_SETTINGS) {
        if (xTaskGetTickCount() - factory_hw_backend.idea_admitted_at < pdMS_TO_TICKS(3000)) return;
        factory_hw_state_lock();
        factory_hw_backend.state.idea.busy = false;
        factory_hw_backend.state.idea.phase = FACTORY_IDEA_FAILED;
        factory_hw_backend.state.idea.error = ESP_ERR_TIMEOUT;
        factory_hw_backend.idea_elapsed_ms = (xTaskGetTickCount() - factory_hw_backend.idea_admitted_at) * portTICK_PERIOD_MS;
        ++factory_hw_backend.state.idea.generation;
        factory_hw_backend.idea_requested = false;
        factory_hw_backend.idea_format_requested = false;
        factory_hw_state_unlock();
        return;
    }
    if (!factory_hw_backend.idea_sleep_lock) err = esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "idea_save", &factory_hw_backend.idea_sleep_lock);
    if (err == ESP_OK) err = esp_pm_lock_acquire(factory_hw_backend.idea_sleep_lock);
    const bool locked = err == ESP_OK;
    if (err == ESP_OK) err = factory_storage_close();
    if (err == ESP_OK) err = factory_hw_backend.idea_format_requested ? factory_storage_format_for_idea_save()
                                                         : factory_storage_mount_for_idea_save();
    if (err == ESP_OK) err = factory_idea_save(factory_idea_device_io(), NAND_ROOT "/ideas",
                                               FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                                               &state, idea_progress, NULL);
    const esp_err_t closed = factory_storage_close();
    ESP_LOGI(TAG, "IDEA save result=0x%x close=0x%x phase=%u copied=%llu/%llu",
             (unsigned)err, (unsigned)closed, (unsigned)state.phase,
             (unsigned long long)state.completed, (unsigned long long)state.total);
    if (err == ESP_OK) err = closed;
    if (err == ESP_OK) {
        /* NAND commit, complete readback and teardown all succeeded. Reset
         * only persistence: this session keeps its selected UI language. */
        const int reset = factory_locale_reset_selection();
        ESP_LOGI(TAG, "IDEA language selection reset=0x%x", (unsigned)reset);
        if (reset != ESP_OK) err = FACTORY_IDEA_ERR_RECORD;
    }
    /* Never let the camera claim GDMA while NAND teardown is incomplete. */
    if (closed == ESP_OK) factory_hw_transition_page(page);
    if (locked) (void)esp_pm_lock_release(factory_hw_backend.idea_sleep_lock);
    factory_key_t keys[FACTORY_KEY_COUNT];
    factory_power_read_keys(keys);
    factory_hw_state_lock();
    if (err != ESP_OK) {
        state.error = err;
        state.phase = FACTORY_IDEA_FAILED;
        state.saved = false;
        if (state.generation == generation) ++state.generation;
    }
    state.busy = false;
    state.checked = true;
    factory_hw_backend.state.idea = state;
    factory_hw_backend.idea_elapsed_ms = (xTaskGetTickCount() - factory_hw_backend.idea_admitted_at) * portTICK_PERIOD_MS;
    factory_hw_backend.state.hardware_page = factory_hw_backend.active_page;
    memcpy(factory_hw_backend.state.system.keys, keys, sizeof(keys));
    factory_hw_backend.idea_requested = false;
    factory_hw_backend.idea_format_requested = false;
    factory_hw_backend.idea_cleanup_pending = closed != ESP_OK;
    factory_hw_backend.storage_checked = false;
    factory_hw_state_unlock();
}
