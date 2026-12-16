// SPDX-License-Identifier: Apache-2.0
#include "factory_system.h"

factory_preferences_t factory_preferences_default(void)
{
    return (factory_preferences_t){.brightness = 80, .volume = 100, .auto_sleep_seconds = 20};
}

static bool auto_sleep_valid(uint32_t value)
{
    return value == 0 || value == 15 || value == 20 || value == 30;
}

bool factory_preferences_valid(const factory_preferences_t *p)
{
    return p && p->brightness >= 10 && p->brightness <= 100 && p->volume <= 100 &&
           auto_sleep_valid(p->auto_sleep_seconds);
}

uint8_t factory_effective_brightness(const factory_preferences_t *p, bool sleeping)
{
    if (sleeping) {
        return 20;
    }
    return p->eco && p->brightness > 30 ? 30 : p->brightness;
}

bool factory_preferences_set(factory_preferences_t *p, factory_setting_t setting, uint32_t value)
{
    if (!p) {
        return false;
    }
    switch (setting) {
    case FACTORY_SETTING_BRIGHTNESS:
        /* Keep the normal-mode preference intact while eco controls output. */
        if (p->eco || value < 10 || value > 100) {
            return false;
        }
        p->brightness = (uint8_t)value;
        return true;
    case FACTORY_SETTING_VOLUME:
        if (value > 100) {
            return false;
        }
        p->volume = (uint8_t)value;
        return true;
    case FACTORY_SETTING_ECO:
        if (value > 1) {
            return false;
        }
        p->eco = value != 0;
        return true;
    case FACTORY_SETTING_AUTO_SLEEP:
        if (!auto_sleep_valid(value)) {
            return false;
        }
        p->auto_sleep_seconds = (uint8_t)value;
        return true;
    default:
        return false;
    }
}

factory_power_source_t factory_power_classify(bool usb_active, bool valid, uint16_t flags,
                                             int16_t voltage_mv, int16_t current_ma)
{
    if (usb_active) {
        return FACTORY_POWER_USB;
    }
    /* BQ27220 BATTPRES bit 3, DSG bit 0. Ambiguous power stays awake. */
    if (!valid || !(flags & (1U << 3)) || voltage_mv < 3000 || voltage_mv > 4500) {
        return FACTORY_POWER_UNKNOWN;
    }
    /* Zero battery current is also normal in low power. It is not cable
     * evidence and must not turn a timer wake into a false USB wake. */
    if (current_ma > 2) {
        return FACTORY_POWER_USB;
    }
    return (flags & 1U) && current_ma < -2 ? FACTORY_POWER_BATTERY : FACTORY_POWER_UNKNOWN;
}

bool factory_usb_update(factory_usb_state_t *usb, factory_system_state_t *state,
                        bool mounted, bool suspended, uint64_t now)
{
    const bool data = mounted && !suspended;
    /* An inconclusive gauge sample is not a new unplug/replug event. */
    const bool powered = data || state->source == FACTORY_POWER_USB ||
        (state->source == FACTORY_POWER_UNKNOWN && usb->powered);
    const bool inserted = (!state->usb_connected && data) || (!usb->powered && powered);
    usb->powered = powered;
    state->usb_link = (uint8_t)(mounted | suspended << 1);
    if (!state->usb_known || data != state->usb_connected) {
        state->usb_known = true;
        state->usb_connected = data;
        ++state->usb_generation;
    }
    /* Host suspend is not proof of a charge-only cable. A confirmed battery
     * interval ends the old host session even if TinyUSB keeps mounted set. */
    if (data || state->source == FACTORY_POWER_BATTERY) {
        usb->host_seen = data;
        usb->announced = false;
    }
    state->usb_power_only = state->source == FACTORY_POWER_USB && !data && !usb->host_seen;
    if (!state->usb_power_only) {
        usb->waiting = false;
    } else if (!usb->announced) {
        if (!usb->waiting) {
            usb->waiting = true;
            usb->power_only_since = now;
        }
        /* Allow enumeration to finish; show one hint per power session. */
        if (now - usb->power_only_since >= 500U) {
            usb->announced = true;
            ++state->usb_power_only_generation;
        }
    }
    return inserted;
}

void factory_key_sample(factory_key_t *key, bool down, uint64_t now)
{
    if (down != key->raw) {
        key->raw = down;
        key->changed_at = now;
    }
    if (now - key->changed_at < 30U) {
        return;
    }
    if (down == key->down) {
        /* A wake pulse can end before a debounced press. A stable release
         * must rearm the next intentional click even in that case. */
        if (!down) {
            key->inhibited = false;
        }
        return;
    }
    key->down = down;
    if (down) {
        key->pressed_at = now;
        key->armed = !key->inhibited;
        ++key->press_generation;
    } else {
        if (key->armed && now - key->pressed_at <= 1000U) {
            ++key->click_generation;
            if (key->click_pair && now - key->clicked_at <= FACTORY_BOOT_DOUBLE_MS) {
                ++key->double_generation;
            }
            key->click_pair = true;
            key->clicked_at = now;
        } else {
            key->click_pair = false;
        }
        key->armed = false;
        key->inhibited = false;
    }
}

void factory_key_consume(factory_key_t *key)
{
    key->click_pair = false;
    key->armed = false;
    key->inhibited = key->raw || key->down;
}

factory_boot_event_t factory_boot_shortcut(factory_boot_shortcut_t *shortcut, const factory_key_t *key,
                                         uint64_t now, bool enabled)
{
    const uint32_t clicks = key->click_generation - shortcut->click_generation;
    const bool paired = key->double_generation != shortcut->double_generation;
    shortcut->click_generation = key->click_generation;
    shortcut->double_generation = key->double_generation;
    if (!enabled) { shortcut->pending = false; return FACTORY_BOOT_NONE; }
    if (clicks) {
        if (paired && (shortcut->pending || clicks >= 2U)) {
            shortcut->pending = false;
            return FACTORY_BOOT_DOUBLE;
        }
        shortcut->deadline = now + FACTORY_BOOT_DOUBLE_MS;
        shortcut->pending = true;
    }
    if (shortcut->pending && now >= shortcut->deadline) {
        shortcut->pending = false;
        return FACTORY_BOOT_SINGLE;
    }
    return FACTORY_BOOT_NONE;
}
