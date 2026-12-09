# mosaico_nand

Mosaico NAND 挂载、只读容量统计与借用块设备缓存。公共头文件位于 `include/`；ESP-IDF 使用 `PRIV_REQUIRES mosaico_nand`，设置 `MOSAICO_BSP_ROOT`。在顶层 `project(...)` 后取得本组件 `COMPONENT_DIR`，包含 `cmake/littlefs_metadata.cmake`；保留组件内脚本及 `factory_lfs_usage.inc`。

使用固定 BSP `5674ab1` 自带的 SPI NAND/Dhara 组件，不能替换为同版本号的 registry 原版。LCD 使用 SPI3，NAND 使用 SPI2；NAND 引脚由 `BSP_NAND_*` 提供：CLK20、D21、Q22、CS23、HOLD24、WP25。默认 QIO 80 MHz，单线 QE 配置阶段最高 20 MHz，短命令轮询只作用于当前 NAND 设备；芯片检测和 QE 策略由上游驱动提供，包含 Zbit。

由一个 worker 串行管理 `/nand`。普通 `factory_storage_mount()` 为只读挂载，不自动格式化或扩容；`info()` 失败时容量未知，不能当作空卷。`close()` 失败保留待清理状态，应重试；不与 BSP 或其他文件系统实例同时持有 NAND/SPI2。SPI 设备、层叠块设备和文件系统仍由本组件管理，不同时调用 BSP 的全局 NAND 初始化入口。

独占写入使用 `mount_for_idea_save()`，不扫描容量。写入方关闭文件并完成 flush/fsync 后，通过 `prepare_readback()` 清缓存，再完整读回校验；最后 `close()`。格式化入口只供业务层明确确认的失败恢复，调用方负责事务、确认与身份检查。

缓存最多占 128 KiB PSRAM，内存不足退回直读。块设备 view 不持有物理设备所有权，不会释放 source；写、擦除、ioctl、sync 在转发前失效缓存。`FACTORY_NAND_PERF_BASELINE` 默认为 OFF，由组件向使用方传播相同策略。

独立使用缓存时，结构体首次置零，重建前先 `deinit()`；view 的使用期不得超过缓存对象与借用 source 的生命周期。所有访问仍由一个任务串行完成。

LittleFS 派生扩展的完整许可随组件保存在 [tools/licenses/littlefs-BSD-3-Clause.txt](tools/licenses/littlefs-BSD-3-Clause.txt)，复制组件时保留此文件与原版权声明。

实机复测只读浏览、相机页面切换时的 NAND SPI 释放，以及获授权的保存、卸载失败重试和断电恢复。底层 NAND 格式和其他 IDEA 的数据须保留；新版构建的离线检查不代替实机验收。
