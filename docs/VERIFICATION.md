# 验证记录

验证日期：2026-12-18（Asia/Shanghai）  
验证板：Orange Pi AI Pro 8T / Atlas 200I A2 / Ascend 310B4  
系统：Ubuntu 22.04.3 LTS，aarch64，Kernel 5.10.0+

> 这是最终整理后的验证摘要。原始逐次诊断记录（含完整命令捕获、日志路径和当时的时间线）保存在开发工作区；本仓库只保留可复现的结论、脚本与截图。

## 1. 系统与连接

| 检查 | 结果 |
| --- | --- |
| 串口 | COM10，CH343，115200 8N1，root 登录成功 |
| 自动登录 | 登录、重连、接管已登录 shell 均正常 |
| SSH | OpenSSH 8.9p1，22 端口，`PermitRootLogin yes`；root 密码登录成功 |
| WiFi | `wlan0` 192.168.76.200/24，SSID「网络不可用」，网关/DNS 192.168.76.91 |
| APT | 华为云镜像 `apt-get update` 成功，0 错误；未安装/升级包 |
| Netplan | 配置使用 eth1，但实际网卡为 eth0，保留为 P3 |
| 时间 | 网络恢复后 NTP 校正，与主机误差约 25 秒 |

## 2. NPU / AI 运行时

| 测试 | 结果 |
| --- | --- |
| `npu-smi` | `Health: Alarm`，Power 0.0 W，Memory 约 5.1/15.6 GB，ECC 0/0 |
| 驱动/固件/CANN | Driver 23.0.0，Firmware 7.3.3.0.b309，CANN 7.0.0 |
| torch / torch_npu | 2.1.0 / 2.1.0.post2+git64bdab5 |
| `torch.npu.is_available()` | **True**（新登录环境） |
| 基础 NPU 算子 | 9 项通过（FP16 Add/MatMul、Conv2d、Linear 前向+反向、Softmax、CrossEntropy、小型 CNN FP16 等） |
| FP32 MaxPool2d | **不支持**：`MaxPoolWithArgmaxV1` 需要 FP16/NC1HWC0 |
| ResNet18 完整前向 | 未在 240 秒内完成（首次算子编译慢） |
| YOLOv5s OM | 加载 1.69 s，热态 41–42 ms/帧；sports_ball 0.93、person 0.84、person 0.60 |
| 摄像头 CAMERA1 | 第三方 IMX219（15P）识别成功：I²C-2 0x10，CHIP ID 0x0219；实时 MJPEG 960×540 @ 15 fps |
| 摄像头 CAMERA0 | 同模组在 CAMERA0 无 I²C 应答；原 OV5647 也不受当前 sensor 库支持 |
| ROS2 | Humble，273 个包，colcon/rosdep/rviz2 存在；topic pub/echo 收到 `hello_from_check` |
| Node.js / npm | 未安装 |

### NPU Alarm 证据链

- `npu-smi info`：Health = Alarm；Power 读数为 0.0 W。
- INA226 初始化/读取失败，日志周期出现 `Get soc power failed`、`FaultMgr event 0x80e3a203`。
- `nputools` 读取 I²C EEPROM 返回 -8005，Product/Model/Serial 为 NA。
- UEFI 日志：`Can't find dtb by boardId 0x280B in dt.img, use dtb.`。
- 根因未确认；本仓库不执行/不提供 NPU Reset、ECC 清除、固件刷写。计算能力实测可用，但不应把 Alarm 当作已解决。

## 3. 控制台功能测试

三个自动化 UI 测试脚本：

- [tools/ui_operator_test.mjs](../tools/ui_operator_test.mjs)：管理员模式、串口多标签、中断、只读拦截、电源按钮取消路径。
- [tools/ui_ssh_peripheral_test.mjs](../tools/ui_ssh_peripheral_test.mjs)：SSH 原生终端、独立 PTY、双标签、只读关闭 SSH、WiFi 扫描、风扇。
- [tools/ui_camera_test.mjs](../tools/ui_camera_test.mjs)：实时摄像头启动、15fps 帧计数、旋转/快照、停止、只读自动停流。

| 功能 | 验证 |
| --- | --- |
| 模式切换 | 切管理员需要确认；切回只读立即恢复过滤 |
| 串口任意命令 | 只读拒绝写命令；管理员可执行；切回只读再次拒绝 |
| 串口中断 | `sleep 30` 被中断；中断后约 0.41 s 释放命令锁，shell 继续可用 |
| 串口多标签 | 2 个标签独立输入/输出/历史，命令路由到发起标签 |
| SSH 登录 | 电脑侧 Paramiko 认证成功，浏览器进入 xterm.js |
| SSH 原生交互 | 可直接键入命令并收到输出；每个标签独立 PTY |
| SSH 多标签 | 建立 2 个独立 SSH 会话；只读切换后全部关闭 |
| SSH 安全 | 只读模式下登录按钮禁用；切只读需确认并关闭 SSH |
| WiFi 扫描 | 串口执行 nmcli 扫描；解析 SSID/信号/安全类型/当前连接 |
| WiFi 选择/密码 | 选择网络、输入密码；只读时连接按钮禁用，管理员后启用 |
| WiFi 失败路径 | 无效 SSID 返回 nmcli 错误；事件/状态中密码未泄露 |
| WiFi 密码脱敏 | `last_command` 显示 `password '***'`；事件文本同样脱敏 |
| 串口历史 | `set -o history` 为 `history off`，避免密码进入板端 bash 历史 |
| 风扇查询 | 串口读取：`manual`，`60%` |
| 风扇设置 | UI 重新应用手动 PWM 与 60%；实际命令和结果通过 |
| 风扇 SSH 回退 | 断开串口后通过 SSH 查询 `manual 60%` 成功，再恢复串口 |
| 风扇自动模式 | **未实际切换**，保持手动 60% |
| 电源同步 | `/api/power {"action":"sync"}` 执行成功 |
| 电源关机/重启 | 未实际触发；验证了确认要求、取消路径与后端拒绝 |
| AI 栈 | torch_npu available True；YOLOv5s 图像识别通过；ROS2 topic 测试通过 |
| 摄像头实时流 | CAMERA1 首次帧约 2.1 s；960×540 MJPEG @ 15 fps（24 s 实测 330 帧）；浏览器端 15 fps，帧计数持续增长 |
| 摄像头亮度根因 | 修复坏注释吞掉的 ISP 线程前同一场景平均亮度 9.3；修复后 6 s 为 166.9，稳定在 159–168，亮帧约 32–51 KB |
| 摄像头安全联动 | 点击停止、切回只读、断开 SSH 均会终止摄像头并清理板端 `vi_stream`/ffmpeg 进程 |
| 摄像头 → YOLO | 单帧推理可运行：早期暗帧约 40–42 ms/帧并检出 `keyboard 0.5186`；曝光修复后当前亮帧（旋转 180°、960×540）约 57 ms/帧、conf 0.4 下 0 检出；连续视频 YOLO 未实现 |

## 4. 环境变量/版本冲突

### 4.1 ROS2 与 Conda Python

```text
default python3  -> /usr/local/miniconda3/bin/python3 (3.9.2)
/usr/bin/python3 -> 3.10.12
ros2 shebang     -> #!/usr/bin/python3
ros-humble-*     -> 273 个包
```

- `ros2` CLI 正常。
- Conda 3.9 直接 `import rclpy` 失败：`rclpy` 是 Python 3.10 构建。
- 新登录 shell 中 ROS2 + torch_npu 可以共存，`torch.npu.is_available()` 为 True。
- **不要在同一 shell 反复 source ROS2**；可能导致 `LD_LIBRARY_PATH`/`PYTHONPATH` 叠加，出现 `libgraph_base.so` 符号异常。重新登录后恢复。

详细接口见 [AI-INTERFACE.md](AI-INTERFACE.md)；ROS2 安装复检的原始记录保存在开发工作区。

### 4.2 摄像头

- 原模组 Camera rev1.3（OV5647）不受支持；后来换成第三方 15P IMX219（Jetson Nano/树莓派通用版）。
- 该模组在 CAMERA0 上无 I²C 应答；**改插 CAMERA1 后成功**：`i2ctransfer -y 2 w2@0x10 0x00 0x00 r2` 返回 `0x02 0x19`（IMX219 CHIP ID）。
- `vi_l1_sample 1 2 1` 能产生 `vi_pipe2_chn0_w1920_h1080.yuv`；CAMERA0 对应的 pipe0 仍无帧。第一帧曾近乎全黑，确认是镜头朝下；摄像头朝上后画面正常。
- 本地平台实时流：基于 `vendor/camera-stream`（厂商 MIPICamera 样例修改）编译的 `vi_stream` 经 SSH fd3 输出 MJPEG；浏览器 `<img>` 直接显示，约 15 fps、960×540。无 V4L2 `/dev/video*`，这是该板厂商 HiISP/VI 路径的正常现象。
- **画面过暗不是环境光或摄像头硬件问题**：厂商 `common/sample_comm_isp.c` 的注释行有截断的 UTF-8 字节，令后面的 `s32Ret = pthread_create(...)` 整句落在 `//` 注释里。因此虽然能取到 YUV 帧，但 ISP0–ISP3 的阻塞运行线程从未创建（`/proc/<pid>/task` 只有主线程和 ACL 线程），AE/AWB 不工作，曝光停留在默认值。修复 `Sample_Comm_Isp_Run()` 并给每个 ISP 设备传独立的静态参数后，线程表出现 `ISP0_RUN`、`ISP1_RUN`、`ISP2_RUN`、`ISP3_RUN`；同一场景平均亮度从 9.3 升到 166.9，稳定在 159–168，颜色和噪点也一起正常。
- 摄像头 → YOLOv5s 单帧端到端推理脚本可运行；曝光修复后的当前亮帧（旋转 180°、960×540）在 conf 0.4 下 0 检出，修复前暗帧曾检出 `keyboard 0.5186`。尚未实现连续视频帧 YOLO。
- 没有修改 DTB、没有运行 `update_dt.sh`。

## 5. 测试边界

- 没有验证 ROS2 导航/建图/业务模型。
- 没有验证 NPU 业务模型或 ResNet18 完整前向。
- 没有完成 OV5647 驱动适配；第三方 IMX219 在 CAMERA0 也不识别，CAMERA1 可实时出帧。
- 实时摄像头只支持单路 CAMERA1 MJPEG，15 fps；未实现连续视频 YOLO 或多路同时采集。
- 没有实际切换 WiFi 网络；失败路径和密码脱敏已测。
- 没有实际触发 UI 关机/重启；之前的 18:03 关机通过直接串口执行并已成功验证。
- Node.js/npm 未安装。

## 6. 关联文档

- [平台介绍](PLATFORM.md)
- [AI 接口与自动化](AI-INTERFACE.md)
- [HTTP API](API.md)
- [启动与操作指南](USER-GUIDE.md)
