# Orange Pi AI Pro 8T · AI 运维台

[![Platform](https://img.shields.io/badge/platform-Orange%20Pi%20AI%20Pro%208T-orange)](https://www.orangepi.org/)
[![NPU](https://img.shields.io/badge/NPU-Ascend%20310B4-red)]()
[![OS](https://img.shields.io/badge/OS-Ubuntu%2022.04%20LTS-blue)]()
[![ROS2](https://img.shields.io/badge/ROS2-Humble-22314E)]()
[![Local](https://img.shields.io/badge/bind-127.0.0.1-black)]()

一个面向 **Orange Pi AI Pro 8T / Atlas 200I A2 / Ascend 310B4** 的本地 Web 运维台：用 **串口 + SSH 双链路**连接开发板，在浏览器里完成巡检、命令执行、原生交互终端、WiFi 管理、PWM 风扇控制，并开放一套可供 **AI Agent** 调用的本地 HTTP/SSE API。

> 验证平台：Ubuntu 22.04.3 LTS (aarch64) · 4 核 CPU · 16 GB 内存 · Ascend 310B4 · CANN 7.0.0 · ROS2 Humble

![控制台总览](shots/overview.png)

## 为什么要做这个

开发板平时通过 USB-TTL 串口和 SSH 分别操作：串口能进底层，但交互不便；SSH 方便，但板端环境、NPU 状态和 WiFi/风扇等外设需要另找入口。这个项目把两条链路和板端信息放到同一个本地面板里，同时保留一串稳定的 HTTP API，方便人操作，也方便 AI Agent/自动化脚本接管。

- **双链路**：串口负责自动登录、只读巡检、命令队列和 WiFi；SSH 负责 xterm.js 原生 PTY 终端。
- **可切换权限**：只读 / 管理员；管理员才可执行完整命令、打开 SSH、设置 WiFi/风扇/电源。
- **板端 AI 栈可见**：NPU、torch_npu、CANN、YOLOv5s OM、ROS2 的环境与验证结果。
- **AI Agent 友好**：JSON API + SSE 终端流；默认只读，危险操作需要显式确认。
- **本地优先**：服务只绑定 `127.0.0.1`，不依赖云服务、不提交凭据。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 串口自动登录 | 识别 `login:` / `Password:`，支持重连接管已登录 shell，并恢复普通提示符/回显 |
| 只读巡检 | 23 条固定读取命令：系统、CPU、内存、磁盘、网络、APT、NPU、软件栈、systemd、开发工具 |
| 串口命令台 | 多标签、读写隔离、命令历史、快捷命令、Ctrl-C 中断；只读模式带高风险命令护栏 |
| SSH 原生终端 | 电脑侧 Paramiko 登录，浏览器内 xterm.js 真实 PTY；多标签；直接键盘输入/Ctrl-C/全屏程序 |
| 实时摄像头 | CAMERA1 的 IMX219 经板端采集 → ffmpeg MJPEG → SSH，在网页中 960×540 @15fps 实时显示；可旋转/下载当前帧 |
| 模式安全 | 默认只读；管理员需确认；切回只读会关闭 SSH 终端并恢复串口过滤 |
| WiFi 管理 | 通过串口执行 `nmcli` 扫描/选择/输入密码连接，密码脱敏，串口 shell 关闭 bash history |
| 风扇 PWM | 当前手动 60%；支持手动/自动、占空比滑块/预设，底层直接执行 `npu-smi set` |
| 电源操作 | 同步磁盘、安全关机、重启、取消定时关机；关机/重启二次确认 |
| AI Agent 接口 | 本地 REST + SSE；完整端点见 [docs/API.md](docs/API.md)，工作流见 [docs/AI-INTERFACE.md](docs/AI-INTERFACE.md) |

## 界面

| 串口命令台 | SSH 原生终端 |
| :---: | :---: |
| [![串口命令台](shots/terminal.png)](shots/terminal.png) | [![SSH 原生终端](shots/ssh-terminal.png)](shots/ssh-terminal.png) |
| 单行命令、只读护栏、多标签、Ctrl-C 中断 | xterm.js 真实 PTY，独立标签，一键发送 |

| 外设控制 | 诊断结论 |
| :---: | :---: |
| [![外设控制](shots/peripherals.png)](shots/peripherals.png) | [![诊断结论](shots/vision.png)](shots/vision.png) |
| WiFi 扫描/连接、风扇 PWM 实时状态 | P0–P3 证据、下一步建议与 YOLO 验证 |

更多截图：[`shots/`](shots/)（模式确认、中断按钮、NPU 测试、YOLO 原图等）。

### 实时摄像头

![CAMERA1 IMX219 实时画面](shots/camera-live.png)

实时页面需要管理员模式 + 已登录的 SSH 连接。启动后通过 SSH 在板端运行 `vi_stream`（厂商 HiISP/VI 样例改编）和 ffmpeg，浏览器拿到的是 MJPEG 流，不是轮询截图。切换只读、断开 SSH 或点击“停止”都会结束板端进程。

## 平台概览

| 项目 | 实测值 |
| --- | --- |
| 开发板 | Orange Pi AI Pro 8T / Atlas 200I A2 |
| NPU | Ascend 310B4 × 1，NPU 内存 15609 MB |
| CPU | 4 核 ARM64；系统 root shell 受 CtrlCPU 限制在 0–2 核，CPU3 属于 AICPU |
| 内存/存储 | 约 15.3 GiB 内存；根文件系统约 30% 已用 |
| 系统 | Ubuntu 22.04.3 LTS，Kernel 5.10.0+，aarch64 |
| NPU 软件 | CANN 7.0.0、Driver 23.0.0、Firmware 7.3.3.0.b309、`npu-smi` 23.0.0 |
| Python / NPU 运行时 | Conda Python 3.9.2、PyTorch 2.1.0、torch_npu 2.1.0.post2 |
| 其他运行时 | ROS2 Humble（273 个包）、Docker 25.0.3（只有 hello-world） |
| Node.js / npm | 板端未安装（开发机测试/截图需要 Node） |
| 当前散热设置 | 手动 PWM 60% |

详细平台说明、AI 栈分层和已知问题见 [docs/PLATFORM.md](docs/PLATFORM.md)。

## 架构

```mermaid
flowchart LR
    Human[浏览器 / 人] --> Web[xterm.js + 控制台 SPA]
    Agent[AI Agent / 自动化] --> API[app.py 127.0.0.1:8765]
    Web --> API
    API -->|pyserial| Serial[USB-TTL COM10]
    API -->|Paramiko SSH| SSH[sshd :22]
    Serial --> Board[Orange Pi AI Pro 8T]
    SSH --> Board
    Board --> NPU[Ascend 310B4]
    Board --> ROS[ROS2 Humble]
```

- 后端：Python 标准库 `ThreadingHTTPServer` + `pyserial` + `Paramiko`。
- 前端：原生 HTML/CSS/JS + 本地打包的 xterm.js 6.0.0 / FitAddon 0.11.0。
- 数据：巡检结果与原始捕获写入 `data/`，串口字节日志写入 `logs/`；这些是本机运行数据，不提交到仓库。
- 没有构建步骤；Web 资源直接由本地服务器提供。

## 快速启动

### 依赖

- Windows / Linux / macOS；
- Python 3.9+，安装：

```bash
pip install -r requirements.txt
```

- 浏览器：Edge / Chrome；
- 串口：USB-TTL（验证为 CH343，COM10，115200 8N1）；
- SSH：板端 `sshd` 已运行，且允许对应用户（验证为 root + 密码登录）。

### 启动（Windows PowerShell）

```powershell
.\start_dashboard.ps1 -BoardPort COM10 -Baud 115200
```

脚本会安全询问开发板 root 密码、启动后台服务并打开 <http://127.0.0.1:8765/>，然后尝试自动连接串口和开始只读巡检。密码只存在于本次启动的后台进程环境变量中，不写入代码或报告。

手动启动：

```powershell
$env:BOARD_PORT = "COM10"
$env:BOARD_BAUD = "115200"
$env:BOARD_USER = "root"
$env:BOARD_PASS = "<root-password>"
python app.py --port 8765
```

详细启动、停止、Linux 串口名、依赖和排障见 [docs/USER-GUIDE.md](docs/USER-GUIDE.md)。

## 使用路线

1. 打开面板，串口自动登录后查看“总览”和“诊断结论”；
2. 需要写操作时，在侧栏 `OPERATION MODE` 切换到“管理员”并确认；
3. 在“操作台”的 `串口命令` 和 `SSH 原生终端` 之间切换；
4. SSH：填写 IP/端口/用户/密码登录；`＋` 新建独立 PTY 标签；底部“一键发送”发送常用命令；
5. 实时摄像头：管理员 + SSH 连接后打开“实时摄像头”，点击“启动实时画面”；默认旋转 180°，可下载当前帧；
6. 外设控制：WiFi 扫描/连接（需要串口），风扇 PWM 查询/设置（手动 60%）；
7. 需要 AI Agent 接入时，直接使用本地 REST/SSE API。

**注意**：`operator` 是防误操作闸门，不是安全沙箱或用户鉴权。SSH 原生终端是真实的 root shell；切回只读会关闭全部 SSH 会话。

## AI 接口

本项目同时提供两类“AI 接口”：

1. **板端 AI 运行接口**：`npu-smi`、PyTorch/torch_npu、CANN/ACL、`ais_bench` OM 推理、ROS2 Humble。
2. **AI Agent 控制接口**：本地 HTTP/SSE API，控制串口、SSH 原生终端、WiFi、风扇、电源和巡检。

- 完整端点、请求/响应与 SSE 格式：[docs/API.md](docs/API.md)
- Agent 工作流、模式权限和安全策略：[docs/AI-INTERFACE.md](docs/AI-INTERFACE.md)

本项目**不提供** LLM 推理服务、OpenAI 兼容端点或 YOLO 专用 REST 接口。板端推理通过 CANN/ACL/ROS2/SSH 使用。

![YOLOv5s 在样例图片上的识别结果](shots/yolo-worldcup.jpg)

## 已验证

- NPU 基础算子/小型 CNN FP16 共 9 项通过；`torch.npu.is_available()=True`
- 板载 YOLOv5s OM 图片推理：3 个检测框，热态约 41–42 ms/帧
- ROS2 Humble 安装与话题 pub/echo 测试通过
- 串口自动登录、命令执行、中断、多标签、只读拦截
- SSH 登录、xterm.js 原生交互、双标签、只读关闭 SSH
- WiFi 扫描/选择/失败路径和密码脱敏
- 风扇手动 PWM 60% 查询与重设，串口断开时 SSH 回退
- 实时摄像头：CAMERA1 上第三方 IMX219（I2C 0x10，chip ID 0x0219）正常出帧；网页 MJPEG 960×540 @15 fps；切只读/断开 SSH 会自动停流
- 画面过暗根因已修复：厂商 `sample_comm_isp.c` 的坏注释吞掉了 `pthread_create`，ISP/AE/AWB 线程从未启动；修复后 `ISP0_RUN`–`ISP3_RUN` 常驻，同一场景平均亮度 9→167/159–168
- 摄像头 → YOLOv5s 单帧推理可运行：热态约 57 ms/帧（本次）；曝光修复后的当前旋转帧在 conf 0.4 下 0 检出，修复前暗帧曾检出 keyboard 0.5186；尚未实现连续视频 YOLO
- 三个 Playwright UI 回归测试通过（`ui_operator_test`、`ui_ssh_peripheral_test`、`ui_camera_test`）

被测环境的真实限制同样记录在仓库里：

- **NPU Health = Alarm**（INA226/功耗采样、I²C EEPROM、UEFI boardId/DTB），根因未确认；计算能用，但不应把 Alarm 当作解决
- 旧 Camera rev1.3 / OV5647 仍不受镜像支持；当前第三方 IMX219 在 **CAMERA1** 工作，CAMERA0 不识别该模组。ISP 自动曝光已修复生效；连续视频 YOLO 尚未实现
- Conda 3.9 与 ROS2 Humble 的 Python 3.10 存在 `rclpy` 解释器冲突
- Node.js / npm 未安装
- FP32 MaxPool2d 不支持；ResNet18 完整前向未完成

完整测试矩阵与边界见 [docs/VERIFICATION.md](docs/VERIFICATION.md)。

## 开发与测试

UI 测试和截图需要 Node.js（程序运行本身不需要）。先启动服务并保持串口/SSH 可用，再执行：

```powershell
npm install
$env:BOARD_PASS = "<root-password>"
node tools\ui_operator_test.mjs
node tools\ui_ssh_peripheral_test.mjs
node tools\ui_camera_test.mjs
node tools\screenshot.mjs
node tools\shot_operator.mjs
```

- `ui_operator_test.mjs`：串口模式、中断、多标签、只读拦截、电源确认/取消；
- `ui_ssh_peripheral_test.mjs`：SSH 原生终端、双 PTY 标签、只读关 SSH、WiFi 扫描、风扇手动 60%；
- `ui_camera_test.mjs`：实时摄像头启动、15fps 帧计数、旋转/快照、停止、只读自动停流；
- `screenshot.mjs` / `shot_operator.mjs`：生成界面截图，结束时切回只读；
- 测试会操作本机服务（切换模式、SSH、WiFi 扫描/无效 SSID、风扇同值重设），不会实际关机/重启或切换当前 WiFi。

串口救援与重新登录：

```powershell
python tools\abort_terminal.py --port COM10
python tools\relogin_serial.py
```

首次部署/重建板端摄像头流程序（需要板卡 SSH 可达）：

```powershell
$env:BOARD_HOST = "192.168.76.200"
python tools\deploy_camera_stream.py
```

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/PLATFORM.md](docs/PLATFORM.md) | 板卡/软件栈、AI 运行接口、已验证结果与限制 |
| [docs/AI-INTERFACE.md](docs/AI-INTERFACE.md) | NPU/ROS2/OM 接口、AI Agent 控制流程与安全策略 |
| [docs/API.md](docs/API.md) | 全部 HTTP / SSE 端点、示例与错误语义 |
| [docs/USER-GUIDE.md](docs/USER-GUIDE.md) | 安装、启动、停止、界面、串口/SSH/WiFi/风扇/电源、排障 |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | 测试项、证据、限制和复现记录 |

## 仓库结构

```text
orangepi-console/
├─ app.py                 本地 HTTP 服务与连接/巡检/外设/SSH API
├─ dsh_serial.py          串口会话、marker 协议、中断与电源动作
├─ ssh_manager.py         Paramiko SSH 连接、PTY、SSE 输出缓冲
├─ camera_stream.py       CAMERA1 实时流管理、MJPEG 解析与状态
├─ diagnostics.py         23 条只读巡检命令及解析
├─ start_dashboard.ps1    Windows 启动脚本
├─ web/
│  ├─ index.html / styles.css / app.js
│  └─ vendor/             xterm.js、FitAddon、许可证
├─ tools/                 运维、测试、截图与串口救援脚本
├─ vendor/camera-stream/  厂商相机样例的 Apache-2.0 修改版与构建说明
├─ shots/                 截图与 YOLO 标注图
└─ docs/                  平台、AI 接口、API、操作与验证文档
```

## 安全边界

- 服务绑定 `127.0.0.1`，没有 TLS/登录鉴权/CSRF token；请只在受信任本机使用。
- 凭据不写入磁盘；API 不返回密码；SSH 密码握手后不保留；WiFi 密码在事件/状态中脱敏。
- SSH 连接、终端和实时摄像头只在管理员模式可用；切回只读会停止摄像头并销毁全部 SSH 会话。
- 实时视频通过已有 SSH 通道回传，不需要给板卡或本机开放新的入站端口，也不经过云端。
- 串口只支持单行命令；交互式安装器请用 SSH 原生终端；卡住可用“■ 中断”。
- 电源按钮关机/重启会断开串口，需物理重新上电/等待重启后重连。
- 不要把此工具作为公网远程管理入口。

## 致谢与许可

- xterm.js 6.0.0 / FitAddon 0.11.0：MIT，许可证随 [web/vendor/](web/vendor/) 保存；
- `vendor/camera-stream` 修改自昇腾 EdgeAndRobotics（Apache-2.0，见该目录 LICENSE/NOTICE/PROVENANCE）；
- Paramiko、pyserial 分别遵循其各自的开源许可证；
- 板载 YOLOv5s 样例与模型来自 Orange Pi / 昇腾样例环境。

本项目采用 [Apache License 2.0](LICENSE)。
