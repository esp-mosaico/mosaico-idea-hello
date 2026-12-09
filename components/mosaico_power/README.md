# mosaico_power

Mosaico ESP32-S31 的按键、电源/USB 状态、设置、GSP 亮度/休眠和震动反馈服务。公共头文件为 `factory_system.h`、`factory_power.h`、`factory_feedback.h`。

ESP-IDF 使用 `PRIV_REQUIRES mosaico_power`，设置 `MOSAICO_BSP_ROOT` 并沿用仓库固定 SDK/BSP 配置。在顶层 `project(...)` 后取得本组件 `COMPONENT_DIR`，包含 `cmake/power.cmake`，应用 I2C 生命周期、双核休眠、重启 DMA 和 DFS 外存隔离的固定 SHA 私有回补。与 `app_display` 联用时还需显示组件的 `cmake/display_power.cmake`。SDK 私有接口限制了硬件移植范围。

DFS 回补保留动态变频：MSPI 调整前等待已接受的 PSRAM 事务完成，实际 CPU/AXI 切换期间冻结外存缓存，随后恢复；缓存已经关闭的调用路径保持原状态。只用于固定 SDK 的 S31 + PSRAM + PM 配置，需要 `CONFIG_RTC_CLK_FUNC_IN_IRAM=y`。脚本只生成 build 内的副本，遇到未知 SDK 或其他集成已经替换的源文件会停止，不能去掉校验继续构建。

I2C 回补包含 RX 缓冲交接、陈旧中断清理，以及探测路径的 PM 锁和超时恢复。探测持有总线互斥锁和对应 PM 锁；失败保留超时状态，下一次探测使用原生总线/FSM 恢复，所有退出路径都释放已取得的锁。软复位可能中断扩展模块的 I2C 读取，实机验收必须检查重启后模块重新就绪，不能只检查 MCU 已启动。

NVS 与 GSP 初始化后，由一个 worker `factory_power_start(ui)`、周期 `poll()`，结束时先 `stop()` 再停止 GSP。`resources_ready` 表示相机、音频、模块、NAND 与 DMA 已安全释放；为 false 时不能进入真正休眠。`read_keys()` 提供同步按键快照。设置沿用 `sysmeta/factory_ui`，震动沿用 Vibe 偏好，跨应用共享。

`stop()` 在 worker 任务中等待定时器、GPIO 恢复、显示暂停及电量计句柄释放成功，失败保留原句柄并重试；不得从 ISR 或 GSP 渲染回调调用，也不能在它完成前销毁 GSP。连续失败只记录首条等待日志，避免堵塞 USB 日志链路。

AI GPIO7、BOOT GPIO61、触摸中断 GPIO6；GPIO/RTC 恢复和首次唤醒输入消费在组件内处理。保留 BSP 板型的 LCD/电源睡眠配置，不直接用于其他板型。失败路径需要重试，不能提前释放 GSP 或跳过 DMA 栅栏。

PC 工程的 `add_subdirectory()` / `target_link_libraries(... mosaico_power)` 只提供 `factory_system` 纯策略和反馈替身，不包含实机电源服务。实机复测普通/省电亮度、音量、两键、USB 枚举、纯供电提示、电池休眠与多次唤醒。
