# 启动与操作指南

## 1. 运行条件

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10/11（开发/验证环境）、Linux、macOS 均可运行 Python 服务；本仓库提供 Windows PowerShell 启动脚本 |
| Python | 3.9+，需安装 `pyserial`、`paramiko` |
| 浏览器 | Edge / Chrome（需支持 EventSource 和 Canvas/DOM 终端） |
| 串口 | Orange Pi 的 USB-TTL（验证使用 CH343，COM10，115200 8N1） |
| SSH | 板端 `sshd` 已运行且允许登录；验证板为 root + 密码登录 |
| 摄像头 | CAMERA1 接 IMX219（当前验证为第三方 15P 模块）；板端已部署 `vi_stream`（`tools/deploy_camera_stream.py`） |
| Node.js | **仅 UI 测试/截图开发需要**；程序运行不需要 Node。xterm.js 静态资源已随仓库放在 `web/vendor/` |
| 外网 | 运行界面不需要；AI 栈/apt/npm 安装需要板卡联网 |

安装 Python 依赖：

```powershell
python -m pip install -r requirements.txt
```

> 使用独立的 Python 虚拟环境更安全。不要把 `BOARD_PASS` 写入仓库或提交到 shell 历史。 

需要使用 Node 的截图/测试工具时：

```powershell
npm install
```

## 2. 启动

### 2.1 PowerShell 脚本（推荐）

```powershell
.\start_dashboard.ps1 -BoardPort COM10 -Baud 115200
```

脚本会：

1. 如未设置 `BOARD_PASS`，在终端里安全询问开发板 root 密码；
2. 启动 `app.py --port 8765`；
3. 等待 `http://127.0.0.1:8765/` 就绪；
4. 打开本地面板，并尝试自动登录串口、执行一次只读巡检。

不想自动登录：

```powershell
.\start_dashboard.ps1 -NoAutoConnect
```

### 2.2 直接启动

```powershell
$env:BOARD_PORT = "COM10"
$env:BOARD_BAUD = "115200"
$env:BOARD_USER = "root"
$env:BOARD_PASS = "<root-password>"
python app.py --port 8765
```

Linux/macOS 上把串口换成 `/dev/ttyUSB0` 等设备名，并使用相同环境变量：

```bash
BOARD_PORT=/dev/ttyUSB0 BOARD_USER=root BOARD_PASS='<root-password>' \
  python app.py --port 8765
```

启动后打开：<http://127.0.0.1:8765/>。

`app.py` 只绑定 `127.0.0.1`。在同一台电脑上，AI Agent 或脚本可访问同一地址的 HTTP API；不做端口转发/反向代理时不存在远程访问入口。

### 2.3 停止

推荐先让服务恢复串口 shell 的提示符和回显，再停止进程：

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/api/disconnect -Method Post `
  -ContentType 'application/json' -Body '{}'
$id = Get-Content .\logs\dashboard.pid
Stop-Process -Id $id
```

或先调用 `POST /api/ssh/disconnect`、`POST /api/mode` 回到只读，再调用 `api/disconnect`。

如果进程被强制结束，板端当前串口 shell 可能保留 `stty -echo` 和私有提示符。可重新用串口软件登录/执行 `stty echo`，或者断开服务后运行：

```powershell
$env:BOARD_PASS = "<root-password>"
python tools\abort_terminal.py --port COM10
```

完整救援/重新登录（会验证 NPU 与 ROS2 环境）：

```powershell
$env:BOARD_PASS = "<root-password>"
python tools\relogin_serial.py
```

## 3. 界面总览

![总览](../shots/overview.png)

侧栏分为：

- **串口连接 / SSH 登录**：两个独立页签，可同时保持两条链路。
- **OPERATION MODE**：只读巡检 / 管理员模式。
- 顶栏“串口在线”和“SSH 在线”状态；巡检快照时间。

主导航：

| 页面 | 作用 |
| --- | --- |
| 总览 | 系统、NPU、网络、开发栈、优先发现、实时事件 |
| 操作台 | 串口命令台 / SSH 原生终端，二者可切换 |
| 实时摄像头 | CAMERA1 的 IMX219 实时 MJPEG 画面与快照 |
| 外设控制 | WiFi 管理、散热 PWM |
| 诊断结论 | 只读巡检的 P0/P1/P2/P3 发现与建议 |

## 4. 操作模式

- 默认 `readonly`：后端用正则护栏拒绝重启/关机、服务变更、安装/升级、删除、网络改写、NPU 改写等串口命令。
- `operator`：解除串口过滤，并解锁 SSH 原生终端、WiFi 连接、风扇修改和电源操作。
- 切到管理员需要确认；切回只读会立即停止实时摄像头并关闭全部 SSH 终端和连接。
- 这个开关是**本地防误操作闸门**，不是用户鉴权/沙箱。能访问本机页面的进程都可以切换。
- 模式不会跨进程重启持久化；服务重启后恢复只读。

![模式切换确认](../shots/mode-confirm.png)

## 5. 串口连接

在左侧「串口连接」页签：

1. 选择端口、波特率，用户默认 `root`；
2. 密码留空可复用启动时注入/后台已保存的凭据；
3. 点击“连接”，等待自动登录和只读巡检。

连接成功后串口命令台支持：

- 浏览器内命令输入和输出捕获；
- 多标签页（最多 8 个），共享同一串口 TTY；标签只隔离显示/历史/草稿，shell 工作目录和环境是共享的；
- 快捷命令、历史记录（↑/↓）、Tab 标签切换；
- 命令执行期间右侧“■ 中断”按钮，通过 `/api/interrupt` 向串口发送 Ctrl-C；交互式安装器卡住时使用；
- 命令执行是串行的，不会并发写同一个 TTY。

### 5.1 串口命令协议限制

- 一次只支持**单行** shell 命令，脚本请用 `;`/`&&` 组合，或改用 SSH 原生终端；
- vim/top/fishros 安装器等全屏交互程序不适合串口 marker 协议；请用 SSH；
- 串口会话连接时执行 `set +o history`，不把 UI 输入写入板端 bash 历史；
- 断开会恢复 `stty echo` 和普通提示符。

## 6. SSH 登录与原生终端

1. 先在左侧模式卡片切换到“管理员”；
2. 点“SSH 登录”页签，填写 IP、端口、用户、密码；
3. 点击“SSH 登录”。成功后页面自动进入操作台，打开一个 xterm.js 原生交互终端；
4. 点 `＋` 可新建另一个 SSH 标签；每个标签是连接上的独立 SSH channel + PTY；
5. 终端内可直接键盘输入，支持全屏程序、Ctrl-C、复制/粘贴和窗口尺寸同步；
6. 底部“一键发送”可向当前标签发送整行命令或 Ctrl-C。

![SSH 原生终端](../shots/ssh-terminal.png)

SSH 细节：

- 登录由电脑侧 **Paramiko** 发起，不是弹出 Windows Terminal；浏览器内是真实 PTY 终端。
- 握手成功后不保留密码；关闭会话/切回只读会销毁 SSH 终端。
- SSE 连接断开时服务端会回收对应 SSH session；不要在标签仍在使用时强制断网络。
- 如果登录失败，先确认板端 SSH 服务、IP、root 权限和网络；状态栏会显示错误。
- 串口与 SSH 可同时连接；SSH 页面右侧仍显示串口电源卡片，电源动作只走串口。

### 6.1 实时摄像头

打开操作台的「实时摄像头」页：

1. 在左侧切到**管理员**；
2. 在「SSH 登录」连接板卡（摄像头流复用这条 SSH 连接，不需要另开端口）；
3. 点击“启动实时画面”；
4. 页面显示 CAMERA1 / IMX219 的 **960×540 MJPEG，约 15 fps**，可勾选“旋转 180°”（当前安装方向倒置），并点“下载当前帧”；
5. 点击“停止”、在左侧断开 SSH，或切回只读，都会终止板端 `vi_stream` 和 ffmpeg。

![实时摄像头](../shots/camera-live.png)

板端路径是 `/opt/camera-stream/src/build/vi_stream`。源码修改版在 `vendor/camera-stream/`，基于 `EdgeAndRobotics` 的 `MIPICamera` 样例，新增了 CAMERA1 连续取帧 → NV21 → ffmpeg → MJPEG 路径。首次部署/重建：

```powershell
$env:BOARD_HOST = "192.168.76.200"
$env:BOARD_PASS = "<root-password>"
python tools\deploy_camera_stream.py
```

注意：CAMERA0 这块板在这个模组上没有 I2C 应答；请使用 CAMERA1。实时流会占用板卡摄像头与部分 CPU，停止后释放。 

摄像头启动后自动曝光需要几秒收敛；如果画面很暗/噪点很多，先确认 `vi_stream` 是包含 ISP 线程修复的版本（`PROVENANCE.md` 第 3 条），板端 `/tmp/vi_stream.log` 应出现 `ISP0_RUN`–`ISP3_RUN`，而不是只有主线程。此时不是环境光问题，也不需要给画面做提亮后处理。

## 7. 外设控制：WiFi

![WiFi 与风扇](../shots/peripherals.png)

WiFi 扫描/连接**只走串口**，SSH 不参与该面板：

1. 确保串口已连接；
2. 打开“外设控制”；
3. 点击“扫描 WiFi”，等待 `nmcli ... --rescan yes` 返回；
4. 从列表选择 SSID，输入密码；
5. 切换到管理员模式；“连接所选 WiFi”启用；
6. 点击连接，查看原始 `nmcli` 输出。

注意：

- 扫描、选择和连接都是对板端 `wlan0` 的真实操作；
- 连接新网络会改变板卡 IP，当前 SSH 连接可能中断；
- 密码不会写入事件/状态/前端命令日志，但 `nmcli` 进程参数中会短暂出现；
- 当前版本不会自动回滚到旧网络。

## 8. 外设控制：散热风扇

实测板卡当前为 **手动 PWM，60%**。页面提供：

- 刷新当前 PWM 模式/占空比；
- 手动 PWM / 自动调速；
- 0–100 滑块和 40/60/80 预设；
- 仅在管理员模式且当前为手动模式时允许设置占空比。

底层命令：

```bash
npu-smi info -t pwm-mode
npu-smi info -t pwm-duty-ratio
npu-smi set -t pwm-mode -d 0      # 手动
npu-smi set -t pwm-duty-ratio -d 60
npu-smi set -t pwm-mode -d 1      # 自动
```

风扇查询优先走串口，串口不可用时使用已连接的 SSH。修改类操作需要管理员模式；当前状态保持手动 60%。

## 9. 电源操作

操作台右侧“电源操作”卡片：

- 同步磁盘：执行 `sync`；
- 安全关机：`sync` + `systemctl poweroff`；
- 重启：`sync` + `systemctl reboot`；
- 取消定时关机：`shutdown -c`。

均要求管理员模式；关机/重启还有二次确认。发送后串口桥会关闭，需人工重新上电，或在重启后重新连接。**面板不会自动上电。**

## 10. 启动/运行排障

| 现象 | 处理 |
| --- | --- |
| 串口打不开/被占用 | 关闭 MobaXterm/PuTTY 等占用 COM 口的程序；确认 CH343 驱动；重新插拔 USB-TTL |
| 一直等登录提示 | 板端可能停在交互程序里；先用 `tools/abort_terminal.py` 或串口软件发 Ctrl-C |
| 断开后串口不回显 | 面板断开时会恢复 `stty echo`；强制结束进程后需手动恢复或用救援脚本 |
| SSH 登录失败 | 检查管理员模式、IP、22 端口、sshd、root 密码；状态 API 返回的错误会显示在提示中 |
| 启动摄像头提示需要管理员/SSH | 先切管理员，再在左侧 SSH 登录；摄像头流复用 SSH，不单独登录 |
| 摄像头页显示“视频流已中断” | 看 `GET /api/camera/status` 的 `last_error`；板端查 `/tmp/vi_stream.log` 和 `pgrep -a vi_stream` |
| 摄像头提示板端程序未部署 | 先在 PC 上运行 `python tools\deploy_camera_stream.py` |
| WiFi 扫描按钮禁用 | 需要串口连接；SSH 不能用于 WiFi 面板 |
| WiFi 连接按钮禁用 | 先扫描并选择 SSID，再切换到管理员模式 |
| 风扇占空比按钮禁用 | 需要管理员模式、已连接串口/SSH，且当前为手动 PWM |
| `ros2` 找不到 | 新登录 shell 已自动 source；旧串口会话可执行 `source /opt/ros/humble/setup.bash` |
| `import rclpy` 失败 | 当前 `python3` 是 Conda 3.9；改用 `/usr/bin/python3` 或退出 Conda 后用系统 Python 3.10 |
| `torch_npu` 导入奇怪错误 | 不要在同个 shell 反复 source ROS2；重新登录或用干净加载顺序，先 Ascend 后 ROS2 |
| 终端页空白 | 确认 `web/vendor/xterm.js` 和 `xterm.css` 存在；刷新页面；查看浏览器控制台 |
| 页面只能本机访问 | 设计如此：服务绑定 `127.0.0.1`，不需要远程暴露 |

## 11. 相关文档

- [HTTP API 参考](API.md)
- [AI 接口与自动化](AI-INTERFACE.md)
- [平台介绍](PLATFORM.md)
- [验证记录](VERIFICATION.md)
