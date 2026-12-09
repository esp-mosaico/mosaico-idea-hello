# mosaico_vision

独立的标准 C 视觉组件：UYVY 到 RGB565、270° 旋转与居中裁切、移动/色块检测、IMU 滤波和相机移动判断。公共头文件位于 `include/`，保持原 `factory_*` API；不依赖 BSP、GSP、应用页面或堆分配器。

ESP-IDF 使用 `PRIV_REQUIRES mosaico_vision`。PC 工程可直接 `add_subdirectory(path/to/mosaico_vision)`，再 `target_link_libraries(my_target PRIVATE mosaico_vision)`；CMake 会导出公共头文件与数学库。

检测工作区用 `factory_vision_workspace_size()` 查询，分配一次后传给 `factory_vision_init()`；当前为 252,100 B，设备上宜放 PSRAM。每个实例由一个任务串行调用，不逐帧分配。`process()` 分析最终显示方向的 RGB565，`draw()` 直接在原图叠框。切换模式、颜色、翻转或输入源时清历史。工作区和图像始终由调用方持有。

`factory_camera_preview_convert()` 支持自定义输出宽高；448×320 是现有应用默认值。此函数不做 DMA cache 同步、不持有相机帧、不提交显示；硬件调用方处理 cache、帧归还与显示栅栏。

输入 UYVY 宽度须为 2–4096 的偶数，高度为 1–4096；输出宽高各为 1–480。非零 stride 须为偶数且不小于输入宽度的两倍，输入/输出容量需覆盖完整图像，两块缓冲区不可重叠。检测器同样只接受不超过 480×480 的 RGB565。工作区可用 `malloc()` 或设备堆分配器取得；`init()` 会拒绝容量不足或未正确对齐的地址，调用后检查返回值。

转换在无有效 UYVY 裁切或参数无效时返回 `false`，不写输出。`process()` 的 `false` 还可能表示未到下一次分析时间（结果沿用缓存）或纯预览模式；分析是否可用看 `result.status`，不能仅凭返回值判断失败。

设备验收关注颜色、裁切/翻转、移动与静止、IMU 方向。应用接入说明见仓库 `docs/components.md`。

ESP-IDF 的体积优化构建对整个逐帧视觉流水线使用 `-O2`，包括掩码清理和区域扫描；算法及采样间隔不随优化档改变。当前 0.1.4 优化对照逐字节核对了 352 帧的检测结果和 RGB565 输出，详见应用的验证状态。
