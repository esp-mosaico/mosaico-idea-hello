# 组件与复用

应用采用三层结构：`main/` 负责启动与服务装配，`app_factory` 负责工厂页面和串行硬件流程，独立组件负责可复用能力。公共应用入口仍为 `app_factory_create()` / `app_factory_destroy()`；抽出的组件保留 `factory_*` 函数名和头文件名，便于现有调用迁移。

## 选择组件

| 组件 | 能力与公共头文件 | 依赖 / 运行环境 |
| --- | --- | --- |
| `mosaico_vision` | UYVY → RGB565、旋转裁切、移动/色块检测、IMU 滤波；`factory_camera_preview.h`、`factory_vision.h`、`factory_imu.h` | 标准 C，可单独在 PC 构建；不持有相机、GSP 或 BSP |
| `mosaico_interact_input` | 双通道 Touch/Key 仲裁、去抖、基线和诊断；`factory_interact_input.h` | 算法可在 PC 使用；实机采样依赖 BSP、Touch 驱动与组件内回补 |
| `mosaico_activity` | 输入边沿与双磁力计稳定变化事件；`factory_activity.h` | 标准 C，无 BSP/UI/RTOS 依赖；使用方配置阈值、有效轴和时间参数 |
| `mosaico_audio` | 提示音、三秒录音、完整或部分录音回放；`factory_audio.h` | BSP codec、PSRAM；由一个任务独占调用 |
| `mosaico_nand` | 只读挂载、容量统计、借用块设备缓存、独占写入挂载；`factory_storage.h`、`factory_storage_cache.h`、`factory_storage_volume.h`、`factory_nand_options.h` | BSP、LittleFS、NAND；由一个任务串行使用 |
| `mosaico_power` | 按键、USB/电源状态、亮度/音量/省电偏好、休眠、震动反馈；`factory_system.h`、`factory_power.h`、`factory_feedback.h` | 实机服务依赖 BSP、GSP、NVS、TinyUSB；PC 构建提供策略与反馈替身 |
| `app_display` | BSP 屏幕/触摸到 GSP 的适配；`app_display.h` | BSP、GSP、显示驱动 |

这些组件不依赖 `app_factory` 的页面、生成的 `bundle_gsp.h`、翻译或 IDEA 身份。`factory_motion_bg.h`、Touch 回补实现及设备内部状态不属于公共接口。组件自己的 `idf_component.yml` 声明硬件依赖；本应用仍在 `main/idf_component.yml` 固定完整依赖集合。

## 从 0.1.3 迁移

0.1.4 保留公共 `factory_*` 函数名和头文件名，将实现移入上表对应组件。已有使用方迁移时：

1. 引入所需的完整组件目录，并在使用方 `CMakeLists.txt` 声明对应组件依赖。
2. 从旧 target 中移除已迁出的同名 `.c` 文件和工厂应用私有 include 路径，改用组件公开的 `include/`。
3. 按下文在顶层 `project(...)` 后包含所需回补入口，并核对固定 SDK/BSP 及配置；保留 SHA 检查。
4. 按自己的页面与任务管理资源生命周期。自动切页路由、镜头前后置阈值和 IDEA 身份由应用决定，复用组件不会自动接管这些业务。

本版本的行为变化见 [更新日志](../CHANGELOG.md)，发布物与验证范围见 [0.1.4 发布说明](releases/0.1.4.md)。

## 接入其他 ESP-IDF 工程

可以将需要的完整组件目录复制到新工程的 `components/`，或通过 `EXTRA_COMPONENT_DIRS` 引用。不要只复制 `.c`，应保留 `include/`、`cmake/`、`tools/` 和依赖声明。

保留源文件的版权和 SPDX 声明；完整 Apache-2.0 文本见仓库 [LICENSE](../LICENSE)，单独分发相关源码时一并携带。NAND 的 LittleFS 派生扩展另附组件内 `tools/licenses/littlefs-BSD-3-Clause.txt`。

硬件服务沿用 [固定 SDK/BSP 和配置要求](build.md)，设置 `MOSAICO_BSP_ROOT` 指向同一 BSP checkout。纯视觉组件无需该环境变量。

```cmake
cmake_minimum_required(VERSION 3.16)
set(ENV{MOSAICO_BSP_ROOT} "/path/to/esp-mosaico-bsp")
set(EXTRA_COMPONENT_DIRS
    "/path/to/hello-mosaico/components/mosaico_vision"
    "/path/to/hello-mosaico/components/mosaico_audio")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(my_mosaico_app)
```

在使用方组件的 `CMakeLists.txt` 中只声明所需能力：

```cmake
idf_component_register(SRCS "main.c" PRIV_REQUIRES mosaico_vision mosaico_audio)
```

引用 `include/` 内的头文件即可，不需要给使用方添加工厂应用的私有 include 路径。C/C++ 调用均受支持。

PC 使用方只需普通 CMake 与 C/C++ 编译器，可链接 `mosaico_vision`、`mosaico_interact_input`、`mosaico_activity` 和 `mosaico_power` 的算法/策略部分；音频只导出 `mosaico_audio_types` 状态类型。NAND、显示、输入采样和电源休眠等硬件实现需要 ESP-IDF，不能把其声明当成 PC 实现。迁移已有工程时，从旧 target 中移除已抽取的同名源文件，避免与新组件重复定义符号。

新工程应按自己的依赖集合生成 `sdkconfig`，再带入 [构建要求](build.md) 中所需的硬件配置。本工程的 USB-only、MbedTLS/PSA 裁剪属于应用配置，不是组件的通用默认值；新增网络或 TLS 依赖时需重新配置相关选项，不能直接复制整份 `sdkconfig`。

### 带驱动回补的组件

硬件服务依赖固定 SHA 的驱动回补。把对应组件加入依赖后，在顶层 `project(...)` **之后**包含相应文件，确保驱动 target 已建立：

```cmake
# Select only the integrations for components used by this application.
idf_component_get_property(nand_dir mosaico_nand COMPONENT_DIR)
include("${nand_dir}/cmake/littlefs_metadata.cmake")

idf_component_get_property(input_dir mosaico_interact_input COMPONENT_DIR)
include("${input_dir}/cmake/interact_input.cmake")

idf_component_get_property(power_dir mosaico_power COMPONENT_DIR)
include("${power_dir}/cmake/power.cmake")

idf_component_get_property(display_dir app_display COMPONENT_DIR)
include("${display_dir}/cmake/display_power.cmake")
```

这些入口会校验原始源码、生成构建目录内的私有副本，并跟踪脚本和扩展文件的变化；重复包含会跳过。SDK/驱动版本不匹配时停止配置，不能去掉 SHA 检查继续构建。S31 + PM + PSRAM 的电源入口还保护 MSPI 和 CPU/AXI 变频期间的外存事务，需要 `CONFIG_RTC_CLK_FUNC_IN_IRAM=y`；其他集成已替换同一 SDK 源时也会停止配置，须先合并回补。电源与显示组件联合使用时需同时包含二者回补。相机采集驱动还需要本工程顶层的 Camera power/DMA 回补与 SDK DVP 先决补丁；纯 `mosaico_vision` 算法不需要这些。

原 `tools/cmake/*.cmake` 和 `tools/patch_*.py` 保留兼容入口，实际 NAND、Touch、电源和显示回补由所属组件维护。新增工程可直接使用组件内入口。

## 调用顺序与资源所有权

| 能力 | 调用顺序 | 所有权与结束条件 |
| --- | --- | --- |
| 视觉 | `workspace_size` → 分配 → `init` → `process` / `draw` | 调用方持有工作区和图像；同一工作区串行使用；切换输入方向或模式时 `reset`；不用后由调用方释放工作区 |
| 相机转图 | 校验 DMA 帧和 cache → `factory_camera_preview_convert` → 提交显示 | 转换本身不分配、不归还相机帧；调用方处理 DMA cache 和 GSP 栅栏 |
| 交互输入 | 模块以 GPIO 模式取得 lease → `start(slot)` → `poll` → `stop` → 关闭模块 | 仅接受 BSP 左槽 0 / 右槽 1；非法编号不访问硬件。`stop` 失败时保留模块 lease，稍后重试；不能提前关闭模块。PC 使用 `update()` 注入原始样本 |
| 音频 | `create` → 空闲时设音量 → `request` → 周期 `tick` → `cancel` / `destroy` | 一个 worker 持有 codec；`cancel` 保留成功采集的部分；`destroy` 清零并释放 PCM |
| NAND | `mount` → 只读访问/`info` → `close` | 不与 BSP 或其他文件系统实例同时挂载；`close` 失败继续重试清理，不抢占 BSP 指定的 NAND SPI（当前为 SPI2） |
| NAND 写入 | 关闭只读挂载 → `mount_for_idea_save` → 写入/关闭文件 → `prepare_readback` → 校验 → `close` | 业务方负责确认、事务和身份策略；组件不自动格式化或删除其他内容 |
| 电源 | 初始化 NVS 和 GSP → `start` → 周期 `poll` → `stop` | 每个进程一个服务；`poll` 的 `resources_ready` 只有在页面外设与 DMA 已安全释放后才为真；停止电源服务后再停 GSP |
| 显示 | `app_display_init` → `esp_gsp_esp_lcd_start` | BSP 持有 panel/touch；4 像素局部刷新对齐是实机要求 |

交互板右槽 KEY_L 为 GPIO11 / CH5，KEY_R 为 GPIO10 / CH4；左槽为 GPIO13 / CH7、GPIO12 / CH6。使用 BSP 槽位映射，不能按右槽 GPIO 硬编码左槽。同模块反复进入可用 `suspend()` 释放运行硬件、保留校准；它仍持有底层单例的配置，模块拔出、更换、其他 Touch 所有者接入或关闭时必须 `stop()`。详见 [输入组件说明](../components/mosaico_interact_input/README.md)。

AI 键 GPIO7、BOOT GPIO61、触摸中断 GPIO6 的唤醒策略由电源组件维护。

`mosaico_power` 保留 `sysmeta/factory_ui` 的设置命名空间，反馈开关沿用 Vibe 偏好；跨工程运行会共享这些偏好。其他板型、设置隔离或不同唤醒来源需要在该组件内适配，不能将当前 ESP32-S31 电源代码直接视为通用 ESP32 驱动。

## 应用层维护入口

| 位置 | 职责 |
| --- | --- |
| `main/main.c` | NVS、资源包、显示、控制器、Iris 的启动装配 |
| `app_factory.c` | 路由、页面绑定、动画、弹窗和控制器生命周期 |
| `factory_backend.h` | 应用快照、命令和后端接口 |
| `factory_backend.c` | worker、命令准入、页面切换、任务/队列生命周期 |
| `backend/factory_backend_camera.c` | 相机 lease、预览缓冲、cache/栅栏、检测工作区、重连 |
| `backend/factory_backend_modules.c` | 模块发现、交互板、LED/IR 和热插拔 |
| `backend/factory_backend_activity.c` | 双磁力计采样、后台输入监听与资源交接；调用独立事件算法 |
| `backend/factory_backend_eeprom.c` | EEPROM 编码、模板/接口确认、分页写入和读回 |
| `backend/factory_backend_files.c` | 文件目录、路径和容量快照 |
| `backend/factory_backend_idea.c` | 保存排队后的事务执行、进度与硬件资源交接 |
| `backend/factory_backend_internal.h` | 上述 worker 模块共享的私有状态与内部操作 |
| `factory_idea_save.c` / `factory_idea_device.c` | 本应用的离线 IDEA、NOR 快照、固定身份和展示资源 |

新增硬件能力优先放入独立组件，应用只负责命令、资源调度和快照；组件不能反向引用页面或修改应用快照。worker 内部函数使用 `factory_hw_` 前缀，公开应用 API 保持 `factory_backend_*`。修改私有状态时同时检查 UI/RPC 的锁、回调释放路径和失败后的重试所有权。

页面切换统一经过 `show()`：先准备目标页，再由 `activate_route()` 提交可见性，不叠加整页明暗过渡。设备使用原子批量更新；PC 桥接兼容路径先显示目标页再隐藏原页，避免中间没有可见页面。

相机和多功能共用 `module_view()` 的加载、就绪、缺失和错误状态。加载时保留页面布局：多功能显示连接提示与中性占位值，相机在预览区域显示提示并保留工具栏；真实缺失或错误显示对应说明。`module_action_ready()` 统一拦截未就绪的硬件操作，返回、帮助和关闭入口继续可用。不要为保持布局而把快照中的 `available` 提前置为真。存储、文件和音频也在原布局内更新进度、空值或错误；新增页面沿用这一规则。

自动切页由 `mosaico_activity` 生成事件，应用决定是否消费：仅首页、相机和多功能之间生效；右侧任意输入的新按下优先进入多功能，摄像头稳定翻折进入相机。启动或恢复时已经按住的输入必须先松开再按下。设置、帮助、录音、保存、休眠和相机工具菜单期间消费但不执行事件，回到首页不补跳。磁力计以两颗传感器的 Z 轴差值判定，阈值针对当前磁铁结构实测配置，不能直接套用到其他机构。

相机页内翻折只更新方向、预览映射和 1.5 秒弱提醒，不重新切页或重开传感器。前置默认水平镜像，现有镜像按钮相对自动映射切换；短暂未知方向保留上一有效映射，方向改变时清空移动检测参考，检测框与显示画面共用坐标。产品端点标定集中在私有 `factory_camera_facing.h`，通用 `mosaico_activity` 不依赖该标定。

共享 I2C 的扫描错误与 DVP 出帧分别判断：只有已占用左侧相机、已验证类型/存在状态、尚未关闭且最近 3 秒持续有有效画面的流，才保留模块就绪和当前连接。确认拔出、类型/所有权改变或画面过期仍进入异常处理。取帧层与转换层遇到短帧均先归还所有权并保留上帧；归还失败不能走短帧容错，必须停止重试清理。

采集采用 CAM 接收门控 → DMA 安全停止 → CAM 帧状态机/FIFO 重置 → DMA 重置并清理旧中断 → DMA 装载 → CAM 接收的顺序。门控的是 MCU 接收器，传感器仍提供像素时钟；关闭传感器必须等 DMA 完成。CAM 的 FIFO reset 不等于帧状态机 reset，GDMA channel reset 也不等于清除独立的 IRQ 锁存。RAW 短帧及描述符耗尽/错误均可暂停接收；安全停止后，视频层提供的当前帧才向视频层归还为无效帧，内部备份帧仍由控制器持有。worker 等待 60 ms 再同步接收器。此路径不关闭传感器、不释放模块 lease、不重建视频缓冲；故障锁存避免终止事件和同批迟到 EOF 重复归还同一缓冲。DMA 无法安全停止或恢复失败仍交回保留所有权的清理流程，不能去掉停机栅栏直接重启传输。RPC `/3` 的 `desc_faults` / `desc_bytes`、`faulted`、`halted` / `resyncs` 用于区分终止事件、采集同步与传感器重开；`timeout_regs` 保留首次出队超时现场，启用信号诊断时跳过已知短帧的主动暂停，保留首次未预期超时。

EOF 和终止回调使用控制器原生 spinlock 与 stop 串行化，并仅在 STARTED 状态处理；stop 返回前等待进行中的回调结束，之后到达的中断不能再装载 DMA 或开启 CAM。回调限于固定视频层的 ISR 安全操作，不能等待任务或反向调用控制器 stop。主机并发检查驱动真实回调和原生 stop 重叠执行，并检查停止后的迟到 EOF/故障均无副作用。

DMA 停止给已接收的命令一个有界排空窗口，再禁止新命令并复查 `reset_avail`；描述符已经 parked 不等同于总线已停止。任何失败都保留原缓冲和控制器，不能使用全局 AXI reset 或仅凭响应计数为零来强制释放。换整块新相机后，普通候选已通过十轮物理翻折及正常/省电页面重启；旧模块在相同纯采集程序下仍会失去输入脉冲。结论及候选身份见[验证状态](verification.md)，不把主机模型或新件的有限窗口当成旧件具体故障部位已确认。

输入 `ready` 表示已确认的机械按键或已标定的 Touch 输入有效。机械按下不能清除其有效性，否则活动层的 `pressed & ready` 会吞掉按下；启动时已按住仍需先松开，GPIO 去抖尚未确认的边沿不得伪造一次按下。对应检查直接串联真实输入、活动算法与自动路由，而非只注入一个已就绪的按下位。

正常软件重启由组合根的 `ESP_SHUTDOWN_HANDLER_REGISTER(..., 0)` 回调管理：先销毁控制器并等待 worker 交回外设，再暂停 GSP/LCD 并保留 UI 到复位。固定 SDK 的静态 shutdown 在动态 USB shutdown 前运行；初始化未完成时保持 SDK 的原复位回退。清理失败及并发加入者都等待资源所有者完成，不能将等待当作已经停止。UI 入口使用 `esp_iris_schedule_restart()` 的延迟派发链路；不得在绘制/解码回调或硬件 worker 内直接调用 `esp_restart()` 并等待自身退出。本流程的实机验收状态见 [验证状态](verification.md)。

销毁应用控制器时，先解除 UI 回调并完成栅栏，再注销本应用成功注册的 RPC，最后停止后端；执行器忙时返回失败并保留控制器供重试。不要在销毁失败后继续停止 GSP。IMU 停止失败也会保留原硬件页面，实际休眠必须等待它停止成功。

## 验证

运行 `python3 -B tools/check.py --test component_reuse --controls`，在临时目录构建、链接并运行可在 PC 使用的组件，覆盖公共头文件和 C/C++ 链接。设备专用实现使用固定 SDK 与 BSP 构建，实测范围见[验证](verification.md)。
