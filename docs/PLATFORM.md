# 平台介绍

本项目的验证平台是 **Orange Pi AI Pro 8T**，产品类型为 **Atlas 200I A2**，搭载 1 颗 **Ascend 310B4** NPU。它运行厂商适配的 Ubuntu 22.04.3 LTS（aarch64）镜像，既适合做端侧视觉/NPU 推理，也可以通过 ROS2 做机器人侧开发。

> 以下数据来自 2026-12-18 的实测环境；重新刷机或升级驱动后请重新核对。详细验证见 [VERIFICATION.md](VERIFICATION.md)。

## 1. 硬件与系统

| 项目 | 实测值 |
| --- | --- |
| 开发板 | Orange Pi AI Pro 8T |
| 产品类型 | Atlas 200I A2 |
| NPU | Ascend 310B4 × 1 |
| NPU 内存 | 15609 MB（`npu-smi` 显示） |
| CPU | 4 核 ARM64 / AArch64 |
| CPU 分配 | 系统/root shell 受 `CtrlCPU` cgroup 限制，通用系统可用 0–2 核；CPU3 属于 AICPU |
| 内存 | 约 15.3 GiB |
| 根文件系统 | 约 30% 已用，剩余约 37 GiB |
| 系统 | Ubuntu 22.04.3 LTS |
| Kernel | Linux 5.10.0+（aarch64） |
| 主机名 | `orangepiaipro` |
| 网络 | `wlan0` 192.168.76.200/24；网关/DNS 192.168.76.91 |
| SSH | OpenSSH 8.9p1，`PermitRootLogin yes`，22 端口 |
| 风扇 | 手动 PWM，60% |

## 2. AI 软件栈

```mermaid
flowchart TB
    A[AI 应用 / 视觉脚本 / ROS2 节点] --> B[PyTorch + torch_npu / ACL / ais_bench]
    B --> C[CANN 7.0.0 / ATC / msprof]
    C --> D[Ascend Driver 23.0.0]
    D --> E[Ascend 310B4 NPU]
    F[Ubuntu 22.04 aarch64] --> A
    F --> C
```

| 层 | 组件 | 实测状态 |
| --- | --- | --- |
| NPU 管理 | `npu-smi` 23.0.0 | 可用；Health = Alarm |
| NPU 驱动 | Driver 23.0.0 / ascendhal 7.35.19 | 已安装 |
| NPU 固件 | 7.3.3.0.b309 | 已安装 |
| CANN | Ascend-cann-toolkit 7.0.0 | 已安装，含 ATC / msprof / TE / ACL |
| PyTorch | Python 3.9.2（Conda base） | torch 2.1.0 |
| NPU 扩展 | `torch_npu` 2.1.0.post2+git64bdab5 | 可导入，`torch.npu.is_available()=True` |
| OM 推理 | `ais_bench.infer.interface.InferSession` | 板载 YOLOv5s OM 图像推理通过 |
| ROS2 | Humble | 273 个包，topic pub/echo 通过 |
| Docker | Docker 25.0.3 | 只拉取过 `hello-world`，没有 ROS2/NPU 镜像 |
| Node.js / npm | 未安装 | — |

## 3. AI 能力实测

### PyTorch / torch_npu

- 已验证基础算子：Add、MatMul（FP16）、Conv2d、Linear 前向与反向、Softmax、CrossEntropy、FP16 Add、小型 CNN FP16 前向，共 9 项通过。
- **FP32 MaxPool2d 当前不可用**：底层 `MaxPoolWithArgmaxV1` 需要 FP16/NC1HWC0，这是当前算子库限制。
- ResNet18 完整前向未在 240 秒内完成（首次算子编译很慢，约 10–106 秒）。
- NPU 算术能力存在，但 **Health = Alarm** 未消失；Alarm 来源目前指向 INA226 功耗/故障采样与板卡 I²C 身份读取链路，需厂商确认，不建议自行 Reset、清 ECC 或刷固件。

### YOLOv5s OM

- 板载样例：`/home/HwHiAiUser/samples/notebooks/01-yolov5/`
- 输入图像 `world_cup.jpg`，模型加载约 1.69 s；预热后约 41–42 ms/帧。
- 检测结果：sports_ball 0.93、person 0.84、person 0.60。
- 推理链使用 CANN/ACL 的 OM 推理接口，不依赖 `torch_npu`。
- **实时摄像头（2026-12-21）**：更换为第三方 15P IMX219 模组后，在 **CAMERA1** 上识别正常（I²C-2 地址 0x10，CHIP ID `0x0219`）。本地平台链接已打通：`vi_stream` 连续取 CAMERA1 → NV21 → ffmpeg MJPEG → SSH → 网页实时显示（960×540 @ 15 fps）。源码与部署见 `vendor/camera-stream/` 和 `tools/deploy_camera_stream.py`。
- **画面过暗根因（已修复）**：厂商 `common/sample_comm_isp.c` 的 UTF-8 注释截断，把 `Sample_Comm_Isp_Run()` 里的 `pthread_create` 整段吞进了 `//` 注释，所以 ISP/AE/AWB 线程从未启动。修复并解决多线程共用 `g_DevId` 的竞态后，进程出现 `ISP0_RUN`–`ISP3_RUN`；同一场景平均亮度从 9 升到 167（6 s）/159–168（稳定），不再需要靠提亮后处理。
- 同一模组在 **CAMERA0** 没有 I²C 应答（旧 Camera rev1.3 / OV5647 也不受当前 sensor 库支持）。这是接口/连接层面的现状，使用时应接 CAMERA1。
- **摄像头 → YOLOv5s 单帧**已跑通：960×540 画面（旋转 180°、q78）热态推理约 40–42 ms；修复前暗帧只检出 `keyboard 0.5186`，曝光修复后的当前旋转帧在 conf 0.4 下无检出。尚未实现连续视频帧推理。详见 [VERIFICATION.md](VERIFICATION.md)。

### ROS2 Humble

- `/opt/ros/humble`，273 个 ROS 包；desktop/base/rviz2/turtlesim、colcon、rosdep 均存在。
- `ros2` CLI 使用 `/usr/bin/python3`（3.10.12）；临时 topic pub/echo 测试成功。
- 默认 `python3` 是 Conda 3.9.2，直接 `python3 -c "import rclpy"` 会因 C 扩展 ABI/解释器版本不匹配失败。
- 可在新登录 shell 中同时使用 ROS2 和 NPU：`ROS_DISTRO=humble`，`torch.npu.is_available()=True`。
- 不要在同一会话反复 `source /opt/ros/humble/setup.bash`；测试中曾因路径叠加导致 `torch_npu` 导入的共享库符号异常，重新登录后恢复。

## 4. 平台边界与已知问题

| 项目 | 状态/结论 |
| --- | --- |
| NPU Health | Alarm；计算可用，根因未确认 |
| NPU 身份信息 | Product/Model/Serial 为 NA；nputools I²C EEPROM 返回 -8005 |
| UEFI DTB | 日志显示 `Can't find dtb by boardId 0x280B in dt.img, use dtb.` |
| INA226 / 功耗读数 | 初始化失败，`Get soc power failed` 周期出现，Power 读数 0.0 W |
| CAMERA1 / IMX219 | 第三方 15P 模组工作正常；I²C-2 0x10，chip ID 0x0219；网页 MJPEG 约 15 fps |
| CAMERA0 | 当前模块无 I²C 应答；原 Camera rev1.3 / OV5647 也不在当前 sensor 库支持范围 |
| 摄像头画质 | ISP/AE/AWB 已修复启动；画面不再偏暗。实时连续帧 YOLO 未实现 |
| 有线网络 | eth0 无载波；Netplan 将 eth1 配置写入而实际网卡名为 eth0 |
| 系统时间 | 重启后曾经由软件时钟恢复；WiFi 与 NTP 正常后与主机误差约 25 秒 |
| Python 冲突 | Conda 3.9 与 ROS2 Humble 的 Python 3.10 |
| Node.js / npm | 未安装 |

## 5. 关联文档

- [AI 接口与自动化](AI-INTERFACE.md)：NPU/ROS2/OM 接口、AI Agent 控制接口和安全策略。
- [HTTP API 参考](API.md)：串口、SSH、实时摄像头、WiFi、风扇、电源的完整端点。
- [启动与操作指南](USER-GUIDE.md)：安装、启动、连接、终端、外设与排障。
- [验证记录](VERIFICATION.md)：测试项、证据与已知限制。
