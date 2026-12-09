# mosaico_interact_input

双通道 Touch/Key 输入仲裁，公共接口在 `include/factory_interact_input.h`。算法包含新样本检查、三频基线、触摸投票、接地去抖、松键抑制和逐路诊断。

`state.ready` 是输入有效位：已确认的机械 Key 和已标定的 Touch 均可就绪。机械按下期间保留有效位；已有有效输入的单次接地候选也保留状态，直到去抖确认。初始按住时不会提前就绪，使用方仍应先观察松开再允许新的按下事件。不要把 `ready` 当作“仅 Touch 基线有效”，或过滤掉已确认的机械按下。

ESP-IDF 使用 `PRIV_REQUIRES mosaico_interact_input`，设置 `MOSAICO_BSP_ROOT`；在顶层 `project(...)` 之后取得本组件 `COMPONENT_DIR` 并包含 `cmake/interact_input.cmake`。必须携带 `tools/` 与三个 `.inc` 扩展。回补校验固定驱动 SHA，仅生成构建私有副本。

模块驱动先以 `MOSAICO_INTERACT_BUTTON_MODE_GPIO` 持有槽位 lease，再由同一个 worker 调用 `factory_interact_input_start(slot)` / `poll()`。退出先 `stop()`，成功后才能关闭模块；部分启动/停止失败需要保留所有权继续清理。适配器独占两路 GPIO/Touch，不与其他 Touch 实例并用。

重复进入同一模块时，可用 `factory_interact_input_suspend()` 代替 `stop()`：成功后扫描、IRQ、控制器和 GPIO 均已释放，仅保留配置、回调注册和成功的硬件校准；下一次 `start()` 重建硬件，重新建立软件基线并清空按压状态。暂停期间仍独占底层 Touch 单例的配置。模块拔出、更换、交给其他 Touch 使用者或工程关闭时，必须调用 `stop()` 完整释放；暂停或停止失败均不得交还模块 lease，须由同一 worker 重试。不同槽位自动丢弃旧校准。默认的 `stop()` 行为保持不变。

右槽：KEY_L GPIO11 / CH5，KEY_R GPIO10 / CH4；左槽：GPIO13 / CH7、GPIO12 / CH6。传入 BSP 槽位，内部映射引脚，不推挽输出高电平。

`start()` 仅接受 `BSP_SUBBOARD_SLOT_LEFT`（0）和 `BSP_SUBBOARD_SLOT_RIGHT`（1）；越界或负数返回 `ESP_ERR_INVALID_ARG`，不改变现有实例或访问引脚。

PC 工程可用 `add_subdirectory()` / `target_link_libraries(... mosaico_interact_input)`，仅编译算法，通过 `factory_interact_input_update()` 注入原始采样；PC 不提供实机 `start/poll/suspend/stop`。设备验收覆盖两路触摸、键轴接地、释放后重新触摸、热插拔与失败清理。
