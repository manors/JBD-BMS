# JBD BMS

[English](#english) | [中文说明](#中文说明)

---

## English

A cross-platform Python CLI tool for reading, monitoring, and configuring **JBD (Jiabaida / Xiaoxiang)** Smart Lithium BMS boards over **BLE (`bleak`, default)** or **UART/RS485 TTL (`pyserial`, fallback)**.

### Beyond the Official Protocol Documentation
This project is built upon [JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf) (V19), **and goes well beyond what is documented in the official PDF**:
- **Full V19 + Legacy `V2.0` Support**: Implements all V19 commands (`0x03`–`0x05`, `0x0A`–`0x0F`, `0xAA`, `0xA2`, `0xE1` priority, `0xE6`, `0xF0`–`0xFB`, `callbackID`, wakeup) **plus** the undocumented legacy single-register EEPROM map (`0x10`–`0x3F`, verified on `04S080L4S80A` FW `V2.0`).
- **Cross-Platform BLE (`bleak`)**: Auto-discovers nearby JBD/Xiaoxiang BMS devices without hardcoding MAC addresses, handles weak-signal retries/reconnects, and reads live LE RSSI via `btmgmt` on Linux (gracefully falling back on Windows/macOS).
- **Flicker-Free Live Monitor (`-w`)**: Double-buffered `watch`-style terminal refresh over a single persistent connection with infinite auto-reconnect.
- **Reverse-Engineered BLE Password System**: Supports `AppKey (0x15)`, 1st-level password (`0x18`), 2nd-level factory password (`0x1B`), setting (`0x16`), and force-clearing (`0x23`) — see [doc/BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md).

### JBD BLE Password Architecture & Its Flaws
Reverse-engineering the official Xiaoxiang/JBDBMS apps (`xiaoxiang.apk`, `JBDBMS_v2.1.3.apk`) and testing on `xiaoxiang BMS V9.0` revealed a convoluted 3-layer BLE password model:
1. **`AppKey` (`0x15`, default `000000`)**: Plaintext 6-byte handshake sent automatically by the app on connect. When a user password is set, `AppKey` alone only allows basic read (`0x03`) and blocks factory mode (`0x00=0x5678`). On an unlocked module, `0x15` immediately returns `0x02` (no password) with zero timeout penalty.
2. **1st-Level Password (`0x18`, user-configured)**: Obfuscated using `((mac_byte ^ psw_byte) + rand_b) & 0xFF` with a 1-byte challenge from `0x17`. Grants factory mode access, **but cannot clear itself (`0x23` is ignored)**.
3. **2nd-Level Password (`0x1B`, hardcoded factory backdoor `151683`)**: Uses the exact same obfuscation. Required to clear the 1st-level password (`0x23`).

**Why this design is broken**: Setting a user password automatically activates `AppKey`, cannot be cleared without the hardcoded factory backdoor `151683`, and the backdoor itself cannot be changed — meaning the password system creates user lockouts without providing real security. Therefore, this tool defaults `--appkey` to `000000` and `--second-password` to `151683`, and allows `--clear-password` directly without requiring old password proof.

### Repository Layout
- `common/`: Shared core library (`protocol.py`, `transport.py`, `actions.py`, `cli.py`) — shared by CLI/MQTT and vendored into standalone integrations such as Home Assistant.
- `cli/`: CLI application (`jbd-cli`) and cross-platform installers (`install.sh`, `install_deps.py`, `install_deps.sh`, `requirements.txt`).
- `custom_components/jbd_bms/`: Self-contained Home Assistant integration (works via ESPHome Bluetooth Proxy or local adapters).
- `doc/`: Protocol specifications ([JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf), [BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)).

### Quick Start

**One-line install (Linux / macOS):**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash
# Then run from anywhere:
jbd-cli -a
```

**Manual install:**
```bash
# Auto-install dependencies (cross-platform, auto-handles PEP 668 / pip / venv)
python3 cli/install_deps.py
# Or on Linux/macOS: ./cli/install_deps.sh
# Or manually: pip install -r cli/requirements.txt

# Auto-scan & read basic status over BLE
python3 cli/jbd-cli

# Read everything (basic info, stats, 0x10-0x3F params, SN)
python3 cli/jbd-cli -a

# Flicker-free live monitor (refresh every 1s)
python3 cli/jbd-cli -w 1

# Specify BLE MAC or password
python3 cli/jbd-cli -m AA:BB:CC:DD:EE:FF --password 111111 -a

# Set / force-clear BLE 1st-level password
python3 cli/jbd-cli --set-password 111111
python3 cli/jbd-cli --clear-password

# Fallback to UART TTL serial mode
python3 cli/jbd-cli --uart -p /dev/ttyACM0 -a
```

---

## 中文说明

基于 Python 的**嘉佰达（JBD / 小象）锂电保护板**命令行工具，默认通过 **蓝牙 BLE（`bleak`）** 连接，保留 **UART/RS485 串口（`pyserial`）** 作为备用模式。

### 基于协议文档，并超越协议文档
本项目以 [JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf)（V19）为基础，同时补齐了官方文档缺失的大量实战能力（详见 [doc/BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)）：
- **兼容新旧固件**：完整实现 V19 全部指令（`0x03`–`0x05`、`0x0A`–`0x0F`、`0xAA`、`0xA2`、`0xE1` 优先级、`0xE6`、`0xF0`–`0xFB`、`callbackID`、唤醒前导），并补充了 V19 文档未收录的经典单寄存器参数表（`0x10`–`0x3F`，已在 `04S080L4S80A` FW `V2.0` 实机验证）。
- **跨平台蓝牙与弱信号容错**：默认自动扫描并连接第一台符合条件的保护板（无需硬编码 MAC），支持断线/弱信号自动重试与无限重连；Linux 下通过 `btmgmt` 实时刷新链路 RSSI，Windows/macOS 下自动平滑回退。
- **无闪烁持续监控（`-w`）**：基于单次长连接 + 双缓冲原地覆写刷新，无清屏闪烁。
- **完整蓝牙密码体系支持**：逆向并实机验证了 `AppKey (0x15)`、一级密码（`0x18`）、二级工厂密码（`0x1B`）、设置密码（`0x16`）与强行清除密码（`0x23`）。

### 嘉佰达蓝牙密码体系与缺陷分析
通过逆向官方 App（`xiaoxiang.apk`、`JBDBMS_v2.1.3.apk`）并在 `xiaoxiang BMS V9.0` 实机验证，其蓝牙模块存在一套相当混乱的三层密码机制：
1. **`AppKey`（`0x15`，出厂默认 `000000`）**：App 连接后静默发送的 6 字节明文握手密钥。模块设密后仅过 `AppKey` 只能读基础信息（`0x03`），无法进工厂模式（`0x00=0x5678`）；若模块未设密码，发送 `0x15` 会立即返回 `0x02` 并直接放行全部权限（无超时损耗）。
2. **一级密码（`0x18`，用户设置）**：需先发 `0x17` 获取 1 字节随机数 `rand_b`，再按 `((mac_byte ^ psw_byte) + rand_b) & 0xFF` 混淆发送。可解锁工厂模式，**但无权清除自身（发 `0x23` 无响应）**。
3. **二级密码（`0x1B`，工厂固定后门 `151683`）**：采用相同混淆算法，拥有完整权限且是**唯一能触发 `0x23` 清空一级密码的凭证**。

**体系问题**：设置一级密码后会自动绑定 `AppKey`，用户无法在不借助工厂后门 `151683` 的情况下清除密码，而工厂后门又固定不可改——整套密码几乎没有真正的安全性，反而容易造成锁死麻烦。因此本工具默认启用 `--appkey 000000` 与 `--second-password 151683` 自动提权兜底，并允许直接 `--clear-password` 强行清密（无需验证原密码）。

### 仓库目录结构
- `common/`：公共核心库（`protocol.py`、`transport.py`、`actions.py`、`cli.py`），供 CLI/MQTT 直接引用，也可拷贝同步至独立运行的 Home Assistant 集成目录。
- `cli/`：命令行应用（`jbd-cli`）与跨平台安装脚本（`install.sh`、`install_deps.py`、`install_deps.sh`、`requirements.txt`）。
- `custom_components/jbd_bms/`：独立的 Home Assistant 集成（支持 ESPHome Bluetooth Proxy 蓝牙代理与本地适配器）。
- `doc/`：协议文档（[JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf)、[BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)）。

### 快速开始

**一行命令在线安装（Linux / macOS）：**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash
# 安装后可直接运行：
jbd-cli -a
```

**手动安装：**
```bash
# 一键自动安装依赖（跨平台，自动处理 python3/pip/venv 与 PEP 668）
python3 cli/install_deps.py
# 或 Linux/macOS: ./cli/install_deps.sh
# 或手动安装: pip install -r cli/requirements.txt

# 默认蓝牙自动扫描并读取基本信息
python3 cli/jbd-cli

# 一次读取全部信息（基本信息、保护统计、0x10-0x3F 全部参数、SN）
python3 cli/jbd-cli -a

# 无闪烁长连接持续监控（默认 2 秒，可指定 1 秒）
python3 cli/jbd-cli -w 1

# 指定 MAC 或一级密码
python3 cli/jbd-cli -m AA:BB:CC:DD:EE:FF --password 111111 -a

# 设置 / 强行清除蓝牙一级密码
python3 cli/jbd-cli --set-password 111111
python3 cli/jbd-cli --clear-password

# 备用 UART TTL 串口模式
python3 cli/jbd-cli --uart -p /dev/ttyACM0 -a
```

---

## License

This project is licensed under the [MIT License](LICENSE). / 本项目采用 [MIT License](LICENSE) 开源协议。
