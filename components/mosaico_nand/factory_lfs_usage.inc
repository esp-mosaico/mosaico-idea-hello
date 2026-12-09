/*
 * Derived from LittleFS's metadata traversal.
 * Copyright (c) 2022, The littlefs authors.
 * Copyright (c) 2017, Arm Limited. All rights reserved.
 * SPDX-License-Identifier: BSD-3-Clause
 * Full license: tools/licenses/littlefs-BSD-3-Clause.txt.
 */

/* Compiled into a build-directory copy of the pinned lfs.c, so private helpers
 * remain private. The upstream source and all upstream API behavior stay intact.
 * Only use this on our exclusive, read-only probe, with no open files/dirs.
 * Capacity statistics are not an integrity scan of each file's data chain. */
lfs_ssize_t factory_lfs_metadata_blocks(lfs_t *lfs)
{
    if (!lfs || !lfs->cfg || lfs->mlist || !lfs->block_count) {
        return LFS_ERR_INVAL;
    }
#ifdef LFS_MIGRATE
    if (lfs->lfs1) {
        return LFS_ERR_INVAL;
    }
#endif
    lfs_mdir_t dir = {.tail = {0, 1}};
    struct lfs_tortoise_t tortoise = {
        .pair = {LFS_BLOCK_NULL, LFS_BLOCK_NULL}, .i = 1, .period = 1,
    };
    uint64_t blocks = 0;
    while (!lfs_pair_isnull(dir.tail)) {
        if (lfs_tortoise_detectcycles(&dir, &tortoise) < 0) {
            return LFS_ERR_CORRUPT;
        }
        blocks += 2;
        int err = lfs_dir_fetch(lfs, &dir, dir.tail);
        if (err) {
            return err;
        }
        for (uint16_t id = 0; id < dir.count; id++) {
            struct lfs_ctz ctz;
            lfs_stag_t tag = lfs_dir_get(lfs, &dir,
                    LFS_MKTAG(0x700, 0x3ff, 0),
                    LFS_MKTAG(LFS_TYPE_STRUCT, id, sizeof(ctz)), &ctz);
            if (tag < 0) {
                if (tag == LFS_ERR_NOENT) {
                    continue;
                }
                return tag;
            }
            if (lfs_tag_type3(tag) != LFS_TYPE_CTZSTRUCT) {
                continue;
            }
            lfs_ctz_fromle32(&ctz);
            if (!ctz.size) {
                continue;
            }
            if (ctz.head >= lfs->block_count || ctz.size > lfs->file_max) {
                return LFS_ERR_CORRUPT;
            }
            /* CTZ traversal visits every index from the last one through zero.
             * The upstream index formula includes skip-pointer overhead exactly;
             * rounding file bytes up to block_size would undercount allocation. */
            lfs_off_t last = ctz.size - 1;
            const lfs_off_t index = lfs_ctz_index(lfs, &last);
            if (index >= lfs->block_count) {
                return LFS_ERR_CORRUPT;
            }
            blocks += (uint64_t)index + 1;
        }
    }
    /* Match esp_littlefs_info's documented clamp for shared metadata references. */
    return (lfs_ssize_t)(blocks > lfs->block_count ? lfs->block_count : blocks);
}
