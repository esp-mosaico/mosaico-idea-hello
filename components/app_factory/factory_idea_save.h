// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define FACTORY_IDEA_PARTS 8U
#define FACTORY_IDEA_ERR_FULL 0x7c01
#define FACTORY_IDEA_ERR_RECORD 0x7c02
/* Skip the advisory space precheck; real write/sync/commit errors still fail. */
#define FACTORY_IDEA_FREE_BYTES_UNKNOWN UINT64_MAX
/* Repository identity, deliberately independent of the display name/version. */
#define FACTORY_IDEA_PROJECT "development-8a7e3201e54b45bfbf4c661193aef563"
/* User-assigned cloud code; keep the local journal identity stable. */
#define FACTORY_IDEA_CODE "100001"

typedef enum {
    FACTORY_IDEA_IDLE, FACTORY_IDEA_CHECKING, FACTORY_IDEA_COPYING,
    FACTORY_IDEA_VERIFYING, FACTORY_IDEA_COMMITTING,
    FACTORY_IDEA_SAVED, FACTORY_IDEA_FAILED, FACTORY_IDEA_FORMATTING,
} factory_idea_phase_t;
typedef struct {
    factory_idea_phase_t phase;
    bool busy, saved, checked, reused, copy_saved;
    uint32_t generation;
    uint64_t completed, total;
    int error;
} factory_idea_state_t;
typedef struct {
    uint32_t offset, size;
    char sha256[65];
} factory_idea_part_t;
typedef struct {
    uint32_t flash_size;
    size_t count;
    char name[33], version[33];
    factory_idea_part_t parts[FACTORY_IDEA_PARTS];
} factory_idea_capture_t;
typedef struct {
    uint32_t schema;
    char project[65], release[65], code[7];
} factory_idea_record_t;

/* All callbacks run on the existing serialized hardware worker. */
typedef struct {
    void *ctx;
    int (*inspect)(void *ctx, factory_idea_capture_t *out);
    int (*read)(void *ctx, uint32_t offset, void *out, size_t size);
    int (*load_record)(void *ctx, factory_idea_record_t *out);
    int (*save_record)(void *ctx, const factory_idea_record_t *record);
    void (*yield)(void *ctx);
    int (*application_size)(void *ctx, uint32_t *out);
    /* Optional device gates: flush read caches before NAND authentication;
     * finish an independently validated source snapshot after streaming copy. */
    int (*begin_verify)(void *ctx);
    int (*finish_capture)(void *ctx, const factory_idea_capture_t *capture);
} factory_idea_io_t;
typedef void (*factory_idea_progress_fn)(const factory_idea_state_t *state, void *ctx);

/* root is the dedicated Ideas directory, never the whole NAND volume.
 * check only reads; save requires the caller's exclusive writable mount.
 * free_bytes may be FACTORY_IDEA_FREE_BYTES_UNKNOWN when usage was not scanned. */
int factory_idea_check(const factory_idea_io_t *io, const char *root, factory_idea_state_t *state);
int factory_idea_save(const factory_idea_io_t *io, const char *root, uint64_t free_bytes,
                           factory_idea_state_t *state, factory_idea_progress_fn progress, void *ctx);
const factory_idea_io_t *factory_idea_device_io(void);
