// SPDX-License-Identifier: Apache-2.0
#include "factory_camera_probe.h"
#include "factory_camera_preview.h"
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/time.h>
#include <unistd.h>
#include "esp_cam_sensor_types.h"
#include "esp_rom_crc.h"
#include "esp_video_device.h"
#include "esp_video_ioctl.h"

#define PHASE_REGISTER 0x3640U

static esp_err_t sensor_control(int fd, uint32_t id, void *data, size_t size, bool write)
{
    struct v4l2_ext_control control = {.id = id, .size = size, .p_u8 = data};
    struct v4l2_ext_controls controls = {.ctrl_class = V4L2_CTRL_CLASS_ESP_CAM_IOCTL,
                                        .count = 1, .controls = &control};
    return ioctl(fd, write ? VIDIOC_S_EXT_CTRLS : VIDIOC_G_EXT_CTRLS, &controls) == 0 ? ESP_OK : ESP_FAIL;
}

static esp_err_t phase_read(int fd, uint8_t *value)
{
    esp_cam_sensor_reg_val_t reg = {.regaddr = PHASE_REGISTER};
    const esp_err_t ret = sensor_control(fd, ESP_CAM_SENSOR_IOC_G_REG, &reg, sizeof(reg), false);
    if (ret == ESP_OK) { *value = (uint8_t)reg.value; }
    return ret;
}

static esp_err_t phase_write(int fd, uint8_t value)
{
    esp_cam_sensor_reg_val_t reg = {.regaddr = PHASE_REGISTER, .value = value};
    esp_err_t ret = sensor_control(fd, ESP_CAM_SENSOR_IOC_S_REG, &reg, sizeof(reg), true);
    uint8_t checked = 0;
    if (ret == ESP_OK) { ret = phase_read(fd, &checked); }
    return ret == ESP_OK && checked != value ? ESP_ERR_INVALID_RESPONSE : ret;
}

void factory_camera_probe_apply(factory_camera_probe_t *p, unsigned mode, unsigned value)
{
    ++p->generation;
    p->samples = 0;
    p->settle = 4;
    memset(p->raw_crc, 0, sizeof(p->raw_crc));
    memset(p->rgb_crc, 0, sizeof(p->rgb_crc));
    if (!((mode == 1U && value <= 1U) || (mode == 2U && value <= 3U) || (mode == 3U && value == 0U))) {
        p->error = ESP_ERR_INVALID_ARG;
        return;
    }
    const int fd = open(ESP_VIDEO_DVP_DEVICE_NAME, O_RDWR);
    if (fd < 0) { p->error = ESP_ERR_INVALID_STATE; return; }
    /* The pinned video open resets the shared DQBUF timeout, including on
     * additional references. Restore the capture owner's bounded wait. */
    struct timeval timeout = {.tv_sec = FACTORY_CAMERA_FRAME_TIMEOUT_MS / 1000U,
                              .tv_usec = (FACTORY_CAMERA_FRAME_TIMEOUT_MS % 1000U) * 1000U};
    esp_err_t ret = ioctl(fd, VIDIOC_S_DQBUF_TIMEOUT, &timeout) == 0 ? ESP_OK : ESP_FAIL;
    esp_cam_sensor_id_t id = {0};
    if (ret == ESP_OK) { ret = sensor_control(fd, ESP_CAM_SENSOR_IOC_G_CHIP_ID, &id, sizeof(id), false); }
    if (ret == ESP_OK && id.pid != 0xda4aU) { ret = ESP_ERR_NOT_SUPPORTED; }
    uint8_t current = 0;
    if (ret == ESP_OK) { ret = phase_read(fd, &current); }
    if (ret == ESP_OK && !p->saved) {
        p->original_phase = current;
        p->saved = true;
    }
    if (ret == ESP_OK && mode != 2U) {
        int enabled = mode == 1U ? (int)value : 0;
        ret = sensor_control(fd, ESP_CAM_SENSOR_IOC_S_TEST_PATTERN, &enabled, sizeof(enabled), true);
        if (ret == ESP_OK) { p->pattern = enabled != 0; }
    }
    if (ret == ESP_OK && mode != 1U) {
        const uint8_t next = mode == 3U ? p->original_phase : (uint8_t)((current & ~3U) | value);
        ret = phase_write(fd, next);
        if (ret == ESP_OK) { current = next; }
    }
    if (ret == ESP_OK) { p->phase = current; }
    if (close(fd) != 0 && ret == ESP_OK) { ret = ESP_FAIL; }
    p->error = ret;
}

void factory_camera_probe_observe(factory_camera_probe_t *p, const void *raw, size_t raw_size,
                                  const void *rgb, size_t rgb_size, uint32_t now_ms)
{
    if (!p->pattern || p->error != ESP_OK || p->samples >= 3U || !raw || !rgb ||
            raw_size != 640U * 480U * 2U || rgb_size != FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT * 2U) { return; }
    if (p->settle) { --p->settle; return; }
    if (p->samples && (uint32_t)(now_ms - p->last_sample_ms) < 1000U) { return; }
    const unsigned index = p->samples++;
    p->raw_crc[index] = esp_rom_crc32_le(0, raw, raw_size);
    p->rgb_crc[index] = esp_rom_crc32_le(0, rgb, rgb_size);
    p->last_sample_ms = now_ms;
}

int factory_camera_probe_format(const factory_camera_probe_t *p, char *out, size_t capacity)
{
    return snprintf(out, capacity,
                    "{\"generation\":%lu,\"error\":%d,\"pattern\":%u,\"phase\":%d,\"original\":%d,\"samples\":%u,"
                    "\"raw_crc\":[%lu,%lu,%lu],\"rgb_crc\":[%lu,%lu,%lu]}",
                    (unsigned long)p->generation, p->error, p->pattern,
                    p->saved ? p->phase & 3 : -1, p->saved ? p->original_phase & 3 : -1, p->samples,
                    (unsigned long)p->raw_crc[0], (unsigned long)p->raw_crc[1], (unsigned long)p->raw_crc[2],
                    (unsigned long)p->rgb_crc[0], (unsigned long)p->rgb_crc[1], (unsigned long)p->rgb_crc[2]);
}
