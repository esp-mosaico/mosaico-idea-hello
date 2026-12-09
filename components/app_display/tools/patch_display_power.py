#!/usr/bin/env python3
"""Keep asynchronous display DMA at CPU_MAX until its actual completion."""
import argparse
import hashlib
from pathlib import Path

PINNED_SHA256 = '96f9715ec51f8d4db188621f4b443035e872fc041fc559af1420e77d246eeb99'


def patch(source):
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('DMA2D source changed; review its power-lock ownership')
    text = source.decode()
    replacements = {
        '#include "esp_check.h"': '#include "esp_check.h"\n#include "esp_pm.h"',
        '    async_color_convert_context_t parent;':
            '    esp_pm_lock_handle_t factory_pm_lock;\n    async_color_convert_context_t parent;',
        '    async_color_convert_request_t request;':
            '    bool factory_pm_held;\n    async_color_convert_request_t request;',
        '    STAILQ_INSERT_TAIL(&ctx->idle_queue, trans, queue_entry);': '''#if CONFIG_PM_ENABLE
    /* Serialize task acquire and ISR release on the same lock handle. */
    if (trans->factory_pm_held) {
        esp_err_t pm_ret = esp_pm_lock_release(ctx->factory_pm_lock);
        assert(pm_ret == ESP_OK);
        (void)pm_ret;
        trans->factory_pm_held = false;
    }
#endif
    STAILQ_INSERT_TAIL(&ctx->idle_queue, trans, queue_entry);''',
        '    trans->request = *request; // copy request to transaction object': '''#if CONFIG_PM_ENABLE
    portENTER_CRITICAL(&color_ctx->spinlock);
    ret = esp_pm_lock_acquire(color_ctx->factory_pm_lock);
    trans->factory_pm_held = ret == ESP_OK;
    portEXIT_CRITICAL(&color_ctx->spinlock);
    ESP_GOTO_ON_ERROR(ret, recycle_and_out, TAG, "acquire DMA2D power lock failed");
#endif
    trans->request = *request; // copy request to transaction object''',
        '    if (ctx->pool) {': '''#if CONFIG_PM_ENABLE
    if (ctx->factory_pm_lock) {
        ESP_RETURN_ON_ERROR(esp_pm_lock_delete(ctx->factory_pm_lock), TAG, "delete DMA2D power lock failed");
    }
#endif
    if (ctx->pool) {''',
        '    ctx->trans_pool = heap_caps_calloc': '''#if CONFIG_PM_ENABLE
    /* DMA keeps writing PSRAM while its submitting task sleeps. */
    ESP_GOTO_ON_ERROR(esp_pm_lock_create(ESP_PM_CPU_FREQ_MAX, 0, "factory_display",
                                        &ctx->factory_pm_lock), err, TAG, "create DMA2D power lock failed");
#endif
    ctx->trans_pool = heap_caps_calloc''',
    }
    for before, after in replacements.items():
        # Idle insertion is also used during initial pool population; it must
        # be patched only inside recycle_trans, while the spinlock is held.
        if before == '    STAILQ_INSERT_TAIL(&ctx->idle_queue, trans, queue_entry);':
            text = text.replace(before, after, 1)
        else:
            if text.count(before) != 1:
                raise ValueError('DMA2D lifecycle anchor is no longer unique')
            text = text.replace(before, after)
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = patch(args.source.read_bytes())
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)


if __name__ == '__main__':
    main()
