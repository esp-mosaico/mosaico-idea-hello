# 更新日志

## 0.1.7 — 2026-12-17

以下为相对 0.1.6 的变化。发布正文和升级说明见 [0.1.7 发布说明](docs/releases/0.1.7.md)。

- 升级上游工作区与子模块依赖：`esp-mosaico-vibe` 至 `9c647e2`、`esp-mosaico-utils` 至 `6dd9695`、`esp-mosaico-bsp` 至 `9221601`；新增 `MOSAICO_VIBE_MODE_ROOT`（固定到 `4e09cedb`）以适配从 `esp-mosaico-utils` 拆出的 `vibe-mode/components/app_ideas/`（保留旧合并布局回退），并在根 `CMakeLists.txt` 显式挂入 `MOSAICO_ESP_IRIS_ROOT`。
- 升级工具链与 Registry 组件：`espressif/esp-gsp` `1.5.1` → `1.12.1`（`gspc` `0.6.1` → `0.13.0`、`sim` `1.5.1` → `1.12.1`）、`espressif/esp_display_present` `1.2.0` → `1.2.4`、`espressif/esp_codec_dev` `1.6.2` → `2.0.0-rc1`（新增未链接传递依赖 `espressif/usb_host_uac` `1.5.1`）。因 `ui_apps.bin` 编译器与格式变更且系统契约升级，安装需使用 `iris system-update`（要求设备 Vibe Mode `>= 0.3.0`）。
- 修复升级 BSP `9221601`（`d9774e5` 默认启用 `psram_dma_direct = true`）后 ESP32-S31 在 DFS（40–320 MHz）下 CO5300 40 MHz QSPI 出现紫色/绿色细横纹与整行水平偏移的问题：通过 `components/app_display/tools/patch_display_dma.py`（SHA-256 锁定）在构建期私有副本中将 `io_config.flags.psram_dma_direct` 恢复为 `false`，继续经由内部 SRAM DMA 缓冲中转，同时保持共享 BSP 不被修改。
- 适配 `esp-gsp 1.6+` 原生模拟器：`components/app_factory/host/CMakeLists.txt` 为新增的 `factory_backend_module` 共享库目标同步配置 `FACTORY_APP_VERSION`、链接库与 `CMAKE_POSITION_INDEPENDENT_CODE ON`，并更新 `tools/verify_factory_ui.py` 与离线 `app_ideas` 主机测试。
- 适配 `esp-gsp 1.12.1` 默认链接能力带来的应用体积增长，将 `tools/firmware-size-budget.json` 软上限调整为 `1792 KiB`（应用）/ `832 KiB`（UI）/ `2560 KiB`（总计）；源码回退版本更新为 `0.1.7`。

## 0.1.6 — 2026-12-16

以下为相对 0.1.4 的变化。发布正文和升级说明见 [0.1.6 发布说明](docs/releases/0.1.6.md)。

- 新增首页空闲 15 秒自动进入 CO5300 硬件 AOD（Idle 模式，亮度上限 20%），息屏计时页保持 AOD，交互或唤醒时恢复正常模式与有效亮度。
- 设置页新增「电池自动休眠」选项（15/20/30 秒或关闭，默认 20 秒），持久化到 `sysmeta/factory_ui`，仅在确认电池供电且未连 USB 时生效。
- 通过 USB 提供与 Vibe Mode 兼容的 Iris `nand` 文件卷（首页/设置硬件页自动挂载）及空白 NAND 初始化 RPC `0x4642/1`。
- 修复通过 USB 访问 `/nand` 后触发重启、`system-update` 或返回 Vibe Mode 时的死锁（避免关机路径在 worker 中调用 `esp_iris_stop()` 阻塞 Iris 协议线程，并保留仍在使用的挂载直至整机数字复位，同时避免取消 USB 自动下载复位标记）。
- 空白 NAND 物理扫描改为支持每块前及格式化前取消（关机、离页、IDEA 保存或 USB 会话变更时返回 `ESP_ERR_NOT_FINISHED`），并在初始化排队/运行期间阻止本机切回 Vibe Mode。
- `FACTORY_CMD_POWER_PROBE` 执行前先排空并卸载 USB NAND；收窄设置页相邻文本标签宽度避免英文边界重叠；`factory_preferences_valid()` 补齐 `auto_sleep_seconds` 范围校验。
- 修复摄像头前后置方向识别偏慢及容易停留在「识别中」的问题：将顶栏方向、切换提示与预览镜像解耦到独立的 `factory_camera_facing` 滤波器，改用带限幅的右磁力计 Z 轴补偿指标（`s1z - clamp(s0z - 180, -180, 180) / 3`，避免右侧局部杂散磁场按 1:1 过减把前置读数拉入死区，同时抵御右侧近距离磁铁；右传感器 Z 轴缺失或溢出时退回仅使用 `s1z`），配合 3 样本中位数 + 当前样本一致门控 + 460/500 µT 迟滞 + 2.5 s 短暂失锁保持并忽略左传感器 Y 轴饱和；在相机阻塞打开/取帧前补采磁力计，单次 I2C 读错退避缩至 250 ms，并放宽 `mosaico_activity` 的 `magnetic_noise_ut`（20 µT）与 `max_sample_gap_ms`（1500 ms）；RPC `0x4641/1` 的 `activity` 对象新增 `facing` 字段并在方向变化时记录日志。
- `merge-bin` 目标自动依赖并包含 `gsp-ui-apps-image`（`ui_apps.bin`），源码回退版本更新为 `0.1.6`。
- 整理 `esp-mosaico/mosaico-idea-hello` 的构建说明、源码包、双语 README 链接格式与实机验收文档。ESP-IDF 工程名为 `hello_mosaico`。
- 更新中文「加入社群」页的企业微信二维码。
- IDEA 更新沿用 ESP-Mosaico 的标准分区布局，保留 `0x210000` 的应用分区和 `0xf00000` 的 UI 分区，方便切换回其他 IDEA。
- BSP 固定到 `5674ab1`，LCD 使用 SPI3 / 40 MHz，NAND 使用 SPI2 / QIO 80 MHz。NAND/Dhara 使用 BSP 实现。
- 当前 IDEA 成功保存或验证后复用时，下次启动重新选择语言。当前会话沿用已选语言。
- 右侧模块描述符长读多次 CRC 失败时改用短读重试，通过完整 CRC 校验后才接受。实机状态见[验证](docs/verification.md)。

## 0.1.4

以下为相对 0.1.3 的变化。发布正文和升级说明见 [0.1.4 发布说明](docs/releases/0.1.4.md)。

### 新增

- 在首页、相机和多功能页，按下右侧交互模块任意一个输入可进入多功能体验；前后翻折镜头可进入相机。
- 相机显示前置/后置状态，前置默认水平镜像；翻折时显示约 1.5 秒的小条提示。
- 自动切页支持页面保护：设置、帮助、录音、保存、休眠和相机工具菜单期间保持当前操作；返回后不补执行旧动作。已经按住的输入需先松开再按下，才产生新的切页动作。

### 体验优化

- 统一各页面的进入与返回流程，修复切页时的闪黑、闪白和亮度跳变；加载状态保留目标页布局与返回入口。
- 多功能页再次进入时复用有效校准，减少等待；优化相机加载和预览更新，减少重复界面提交。
- 完善 Touch/Key 来源图标及按下、松开反馈，避免尚未就绪时显示误导状态。
- 录音可提前停止，并按实际录下的长度回放；离开页面后释放录音。
- 省电模式限制实际亮度并保留普通模式的亮度偏好，退出省电后恢复。

### 稳定性与正确性

- 完善相机短帧、描述符终止事件、接收同步与 DMA 安全停止，防止迟到回调重复归还缓冲；相机页内翻折只更新朝向与镜像，不主动重开传感器。
- 加强启动、软件重启、资源关闭及失败重试的所有权管理，保留显示栅栏与动态变频期间的外存保护。
- IDEA 保存复用同时核对项目、实际长度与内容身份；修复等长但应用、UI 或分区表内容不同仍保留旧副本的问题。新写入与复用均执行相应完整性校验，提交失败保留旧副本。
- 源码导出使用自己的文件清单，在其他 Git 仓库内也保持相同的文件范围。

### 开发与复用

- 将视觉、活动检测、Touch/Key、音频、NAND、电源与显示能力整理为七个可独立接入的组件；工厂页面、调度和业务身份保留在 `app_factory`。
- 保留现有 `factory_*` 公共函数名和头文件名，补齐独立 C/C++ 使用方、依赖与生命周期说明；组件接入见 [组件与复用](docs/components.md)。
- 固定版本的驱动回补随组件维护，在构建目录生成私有副本；补充构建、诊断、源文件清单和交付说明。

### 验证范围

历次候选的覆盖范围及当前待验收项见[验证](docs/verification.md)。
