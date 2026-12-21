# HTTP API 参考

本地操作台服务地址：`http://127.0.0.1:8765`

- 仅监听 `127.0.0.1`，没有用户鉴权，不是远程管理接口。
- 默认模式为 `readonly`。`operator` 会解除串口命令过滤，并解锁 SSH、WiFi 连接、风扇修改和电源操作。
- 很多“逻辑失败”端点仍返回 HTTP 200，响应里带 `ok: false` 和 `error`；调用方应同时检查 HTTP 状态和 `ok` 字段。
- 示例中的 `<password>`、`<board-ip>` 需要替换为实际值；不要把真实凭据提交到仓库或日志。

## 1. 状态与只读数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/status` | 服务、串口、SSH、巡检进度、报告摘要、端口 |
| GET | `/api/report` | 最近一次只读巡检的完整 JSON；未生成时 404 |
| GET | `/api/ports` | 可用串口列表及 VID/PID/描述 |
| GET | `/api/events?after=N` | 自事件 ID N 之后的串口/SSH/模式事件 |
| GET | `/api/session` | 串口会话信息（不含密码） |

`/api/status` 的核心字段：

```json
{
  "mode": "readonly",
  "read_only": true,
  "session": {
    "state": "connected",
    "port": "COM10",
    "baud": 115200,
    "username": "root",
    "last_command": "npu-smi info",
    "event_count": 123
  },
  "ssh": {
    "state": "disconnected",
    "host": "192.168.76.200",
    "port": 22,
    "username": "root",
    "session_count": 0,
    "has_password": false
  },
  "collecting": false,
  "report": {
    "ready": true,
    "generated_at": "2026-12-18T23:31:12+08:00",
    "summary": { "critical": 1, "warnings": 1, "info": 5 }
  }
}
```

`session.state` / `ssh.state` 可能为 `disconnected`、`connecting`、`connected`、`error`。`has_password` 只表示内存里是否有可复用密码，不返回密码本身。

## 2. 串口连接与巡检

| 方法 | 路径 | 请求体 |
| --- | --- | --- |
| POST | `/api/connect` | `{port, baud, username, password, collect}` |
| POST | `/api/disconnect` | `{}` |
| POST | `/api/report/refresh` | `{}` |

- `/api/connect` 的 `port` 省略时使用默认端口；`collect` 默认为 `true`，会异步开始只读巡检。串口已连接时再次调用会复用当前会话。
- `/api/disconnect` 会先恢复板端当前 shell 的 `stty echo` 和普通提示符，再关闭串口，避免 MobaXterm/PuTTY 接手时看不到输入。
- `/api/report/refresh` 只是触发后台巡检，需轮询 `/api/status` 或 `/api/events` 等待完成。巡检命令由 [diagnostics.py](../diagnostics.py) 固定，只执行读取型操作。

## 3. 模式与串口命令

### 3.1 模式切换

```http
POST /api/mode
Content-Type: application/json

{"mode": "operator", "confirm": true}
```

| 请求 | 结果 |
| --- | --- |
| `{"mode":"readonly"}` | 切回只读；如果当前有 SSH，会立即关闭 SSH 连接和全部 SSH 终端 |
| `{"mode":"operator","confirm":true}` | 解除串口过滤，并允许 SSH/风扇/WiFi 连接/电源 |
| `{"mode":"operator","confirm":false}` | 400，明确要求确认 |
| 其他 mode | 400 |

模式切换只保存在本进程内存，后台服务重启后恢复 `readonly`。

### 3.2 执行命令

```http
POST /api/command
Content-Type: application/json

{"command": "npu-smi info"}
```

响应：

```json
{
  "ok": true,
  "command": "npu-smi info",
  "output": "...",
  "exit_code": 0,
  "duration_ms": 684,
  "timed_out": false,
  "interrupted": false
}
```

- 只读模式：先经过正则过滤（约 1000 字符上限），高风险命令返回 `ok: false, blocked: true`。
- 管理员模式：不再用命令正则拦截；仍要求**单行**，上限 3000 字符。
- 只支持单行 shell 命令。需要整行脚本或全屏交互程序时用 SSH 原生终端。
- 超时：只读 90 秒，管理员 300 秒；超时会发送 Ctrl-C。只读巡检进行期间不能执行终端命令。
- 命令历史使用 UI 自己的记录；串口 shell 初始化时执行了 `set +o history`，不把命令写进板端 bash 历史。

### 3.3 中断

```http
POST /api/interrupt
Content-Type: application/json

{}
```

向当前活跃的串口命令发送 Ctrl-C，并通知正在等待的 `/api/command` 提前结束。响应类似：

```json
{"ok": true, "interrupted": true, "command": "sleep 30", "message": "已发送 Ctrl-C"}
```

该端点只对当前串口命令有效；SSH 终端请直接发送 `\x03` 或使用 `Ctrl-C` 一键按钮。交互式安装器卡死时，这是串口侧的“停止”操作。

## 4. 电源动作

```http
POST /api/power
Content-Type: application/json

{"action": "sync", "confirm": false}
```

| action | 命令 | 管理员 | confirm |
| --- | --- | --- | --- |
| `sync` | `sync` | 是 | 不需要 |
| `cancel` | `shutdown -c` | 是 | 不需要 |
| `poweroff` | `sync` + `systemctl poweroff` | 是 | 必须 `true` |
| `reboot` | `sync` + `systemctl reboot` | 是 | 必须 `true` |

电源动作只通过**串口**执行。关机/重启发送后本地串口桥关闭并进入 `disconnected`；需要重新上电/等待启动后重新连接。关机/重启按钮在 UI 中另有二次确认。

## 5. SSH 接口

SSH 登录由电脑侧 Paramiko 发起，浏览器/Agent 通过 REST + SSE 操作一个真实 PTY。

| 方法 | 路径 | 请求体 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/ssh/connect` | `{host, port, username, password}` | 管理员模式；建立 SSH 基础连接 |
| POST | `/api/ssh/disconnect` | `{}` | 关闭基础连接和全部 SSH 终端 |
| POST | `/api/ssh/tabs` | `{cols, rows, title?}` | 在基础连接上开一个独立 shell/PTY |
| GET | `/api/ssh/stream?session=...` | — | SSE 输出流 |
| POST | `/api/ssh/input` | `{session, data}` | `data` 为 base64 原始按键字节 |
| POST | `/api/ssh/resize` | `{session, cols, rows}` | 调整 PTY 行列 |
| POST | `/api/ssh/close` | `{session}` | 关闭一个 SSH 标签 |

### 5.1 登录

```http
POST /api/ssh/connect
Content-Type: application/json

{"host":"<board-ip>","port":22,"username":"root","password":"<password>"}
```

成功后返回 `/api/status` 的结构。密码只在握手请求中使用；握手成功后 manager 不再保留密码，状态和响应不会回传密码。

SSH 登录额外要求板端 `sshd` 正在监听、允许对应用户登录。验证板为 OpenSSH 8.9p1，`PermitRootLogin yes`。错误会返回 400（参数/模式错误）或 500/502 风格的错误响应，并带 `status` 字段。

### 5.2 打开终端标签

```http
POST /api/ssh/tabs
Content-Type: application/json

{"cols": 120, "rows": 32, "title": "SSH 1"}
```

响应：

```json
{"ok": true, "session_id": "ssh-1-22c0ba", "title": "SSH 1"}
```

每个标签是一个独立 SSH channel + PTY，不是共享同一条 shell。

### 5.3 SSE 输出流

```http
GET /api/ssh/stream?session=ssh-1-22c0ba
Accept: text/event-stream
```

服务器返回 `text/event-stream`，事件格式：

```text
event: output
data: <base64 of raw terminal bytes>

event: closed
data: {"reason":"终端已关闭"}
```

- `output` 事件的 data 是 base64；解码后直接交给终端解析器（CSI/ANSI、UTF-8 多字节都可能在中途被切分，建议用流式解码）。
- 没有新数据时每约 15 秒发 `: ping` 注释。
- **连接断开时服务端会关闭该 SSH session**，因此不要随意断开 SSE；重连需要重新创建标签。
- 一个 session 应该只接入一个 SSE 流。

### 5.4 输入与 resize

```python
import base64, json, urllib.request

def post(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8765" + path, data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req).read().decode())

session_id = "ssh-1-22c0ba"
post("/api/ssh/input", {
    "session": session_id,
    "data": base64.b64encode(b"echo hello\r").decode(),
})
post("/api/ssh/resize", {"session": session_id, "cols": 120, "rows": 40})
```

- 输入使用 base64，浏览器通常发送字符级按键；Agent 可以合并为整行发送。
- Ctrl-C 就是字节 `\x03`。
- 输入必须按顺序发送；并发 POST 可能乱序。xterm 前端用本地队列保证顺序。
- 关闭标签用 `/api/ssh/close`，或断开 SSE（服务端会回收）。

## 6. WiFi 接口

WiFi 管理只走**串口**，不会走 SSH；扫描需要串口已连接，连接需要管理员模式。

| 方法 | 路径 | 请求体 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/wifi/scan` | `{}` | 执行 `nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list --rescan yes` |
| POST | `/api/wifi/connect` | `{ssid, password}` | 执行 `nmcli device wifi connect ... ifname wlan0` |

扫描响应示例：

```json
{
  "ok": true,
  "current": "网络不可用",
  "networks": [
    {"ssid":"网络不可用","signal":100,"security":"WPA2","open":false,"active":true},
    {"ssid":"HY","signal":80,"security":"--","open":true,"active":false}
  ]
}
```

扫描会按 SSID 去重（保留最强信号/当前连接标记）；空 SSID 的隐藏网络不进入列表。

连接示例：

```http
POST /api/wifi/connect
Content-Type: application/json

{"ssid":"<ssid>","password":"<password>"}
```

- 密码不会出现在命令事件、状态 `last_command` 或响应中；命令显示为 `password '***'`（仅进程参数中可能短暂出现）。
- 失败时 `ok` 为 false，`exit_code` 来自 `nmcli`，`output` 包含原始错误。
- 当前实现不会自动切换回旧网络；连接新网络会导致 SSH 连接短暂中断，需重新连接。

## 7. 风扇接口

风扇命令优先走串口；串口不可用时使用已连接的 SSH。查询只读可用；修改模式/占空比需要管理员模式。

| 方法 | 路径 | 请求体 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/fan/query` | `{}` | 查询 `pwm-mode` 与 `pwm-duty-ratio` |
| POST | `/api/fan/mode` | `{"mode":0}` / `{"mode":1}` | 0 手动、1 自动 |
| POST | `/api/fan/duty` | `{"duty":60}` | 仅手动模式；范围 0–100 |

查询响应：

```json
{
  "ok": true,
  "mode": "manual",
  "duty": 60,
  "transport": "serial",
  "output": "pwm-mode: manual\npwm-duty-ratio: 60"
}
```

- 底层命令：`npu-smi set -t pwm-mode -d 0|1`、`npu-smi set -t pwm-duty-ratio -d N`。
- 设置操作会返回设置后的查询结果，并带 `set_output`。
- 当前验证状态是手动 60%；修改占空比前必须先处于 manual。

## 8. 实时摄像头接口

实时摄像头复用已经建立的 **SSH** 连接：板端 `vi_stream` 从 CAMERA1 连续取帧 → ffmpeg 编码 MJPEG → SSH fd 3 → 本服务解析 → 浏览器 MJPEG。要求管理员模式且 SSH 已连接。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/camera/start` | 启动实时流；请求体可选 `{"fps":15}`（1–30） |
| POST | `/api/camera/stop` | 停止实时流并结束板端进程 |
| GET | `/api/camera/status` | 当前摄像头流状态 |
| GET | `/api/camera/stream` | `multipart/x-mixed-replace; boundary=frame` MJPEG 实时流 |
| GET | `/api/camera/frame.jpg` | 最新一帧 JPEG（用于快照/调试） |

启动响应（`start` 最多等待约 8 秒看首帧）：

```json
{
  "ok": true,
  "camera": {
    "state": "streaming",
    "active": true,
    "streaming": true,
    "width": 960,
    "height": 540,
    "fps": 15.0,
    "target_fps": 15,
    "frame_count": 1,
    "frame_seq": 1,
    "last_frame_age_ms": 12,
    "camera": "CAMERA1",
    "sensor": "IMX219",
    "last_error": null
  }
}
```

- `state`：`idle` / `starting` / `streaming` / `error`。
- 只读模式调用 `start` 返回 `{"ok":false,"error":"..."}`；SSH 未连接同样会失败。
- 板端程序路径 `/opt/camera-stream/src/build/vi_stream` 必须已部署（`tools/deploy_camera_stream.py`）。
- `stream` 需要摄像头处于 active；否则返回 HTTP 503 JSON。每个连接独立读共享的最新帧。
- 摄像头实现在内存中只保留最新 JPEG，不落盘；`/api/camera/frame.jpg` 返回的也是最新帧。
- 停止摄像头、切回只读、调用 `/api/ssh/disconnect`、重新 `/api/ssh/connect` 或退出服务，都会发送板端清理命令并释放 `vi_stream`/ffmpeg 进程。
- 当前视频 960×540 MJPEG、约 15 fps；浏览器里可直接用 `<img src="/api/camera/stream">` 显示。视频流不经过云，也不需要开放新的入站端口。

`/api/status` 中也包含同样的 `camera` 对象。SSE（`/api/ssh/stream`）用于交互终端，与摄像头 MJPEG 是两条独立通道。

## 9. 事件与错误语义

`GET /api/events?after=N` 返回：

```json
{"events":[{"id":1,"ts":179760...,"kind":"command","text":"npu-smi info","command":"npu-smi info"}]}
```

常见 kind：`info`、`warning`、`error`、`command`、`result`、`timeout`、`interrupt`、`state`。SSH 登录/标签关闭也会写入这里的 `info` 事件；SSH 原生终端的每个按键不会逐字写入事件日志。

API 失败时：

- 参数/模式错误：HTTP 400
- 连接/SSH 认证失败：HTTP 500/502 或 200 + `ok: false`
- 业务拒绝：多为 HTTP 200 + `{"ok": false, "error": "..."}`
- 未知路径：404

## 10. 安全与限制

- 服务绑定本机回环地址，没有 TLS/鉴权/CSRF token；请只在受信任的本机使用。
- `/api/mode` 的 `confirm` 是防误触确认，不是认证。
- 串口命令正则护栏只在 `readonly` 模式；`operator` 命令由执行者负责。
- SSH 只在 `operator` 模式可建立；切回只读会立即销毁所有 SSH 终端和 shell。
- SSH 终端是真实 root shell；可执行任意命令和交互式程序。Agent 应默认只读并请求人工确认。
- 电源/风扇/WiFi 连接会改变硬件/网络状态；关机、重启必须显式确认。
- 摄像头实时流复用 SSH，只在管理员模式可用；切回只读会停止板端采集进程。视频只经本机 SSH 通道，不监听额外端口。
- 本 API 不提供 LLM 推理、YOLO 专用推理端点或文件上传接口；这些能力在板端通过 CANN/ACL/ROS2/SSH 使用。

更多 AI Agent 使用建议见 [AI-INTERFACE.md](AI-INTERFACE.md)。
