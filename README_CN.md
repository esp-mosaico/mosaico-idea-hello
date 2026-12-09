# 你好，Mosaico

[🌐 English Version](./README.md)

| 支持的开发板 | 芯片目标 |
| --- | --- |
| ESP-Mosaico | `esp32s31` |

「你好，Mosaico」是 [ESP-Mosaico](https://github.com/esp-mosaico) 的入门 IDEA。可以直接体验屏幕、运动传感器、麦克风和扬声器，也可以连接相机和交互模块体验更多功能。

<img src="website/images/home-zh.png" width="240" alt="你好，Mosaico 首页"> <img src="website/images/interaction-zh.png" width="240" alt="显示彩灯及传感器状态的多功能体验页">

## 在 ESP-Mosaico 上运行

点击 **下载 IDEA** 获取已发布的安装包。[IDEA 中心的「你好，Mosaico」](https://mosaico.ai/zh-hans/software/TzQdDX46DmsB)

从源码安装或读取日志时，请使用 USB 数据线。[构建与安装指南](docs/build.md#install-a-system-update)

| 可选模块 | 接口 | 可体验的功能 |
| --- | --- | --- |
| 相机 | 左侧 | 实时预览、移动检测、色块检测 |
| 交互 | 右侧 | 触摸、按键、彩灯、环境光、人体感应和红外 |

开机出现语言选择时，选择所需语言。首页提供「相机预览」和「多功能体验」。正常启动时会记录 `Hello Mosaico UI ready`。单击 **AI** 键返回首页，在首页再次单击可息屏。单击 **BOOT** 键打开设置。

## 浏览器预览

在仓库根目录启动静态服务器，再用浏览器打开预览。预览使用模拟的硬件输入。

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

[打开中文预览](http://127.0.0.1:8080/app/?lang=zh)

## 开发

- [构建与安装 IDEA](docs/build.md) · `hello_mosaico` 工程面向 ESP32-S31，构建需要固定版本的 Vibe Mode 源码。
- [组件与复用](docs/components.md) · 公共头文件、依赖与资源所有权。
- [贡献指南](CONTRIBUTING.md) · 代码风格、拉取请求和检查。
- [验证状态](docs/verification.md) · 实机检查与发布状态。
- [更新日志](CHANGELOG.md) · [0.1.4 发布说明](docs/releases/0.1.4.md)
- [设备使用说明](website/readme.md)

## 常见问题

- 如果模块未被识别，请按上表检查接口，并打开设备上的「遇到问题」。
- 如果设备能供电但工作区找不到它，请换用 USB 数据线，并在 Vibe 工作区运行 `python mosaico.py iris list`。
- 如果 CMake 找不到 `MOSAICO_UTILS_ROOT`，请按[构建指南](docs/build.md#required-checkouts)核对源码目录和版本。

## 许可证

带有 Apache-2.0 声明的源码适用 [Apache License 2.0](LICENSE)。附带素材和署名见 [NOTICE](NOTICE.md)。
