# JBD BMS

[English](#english) | [中文说明](#中文说明)

A toolkit for **JBD (Jiabaida / Xiaoxiang)** Smart Lithium BMS boards, featuring a cross-platform **CLI tool (`jbd-cli`)** and a **Home Assistant integration (`custom_components/jbd_bms`)** with **ESPHome Bluetooth Proxy** support.

---

## English

### Repository Layout
- `common/`: Shared core library (`protocol.py`, `transport.py`, `actions.py`, `cli.py`).
- `cli/`: Cross-platform CLI (`jbd-cli`) and auto-installers (`install.sh`, `install_deps.py`, `install_deps.sh`, `requirements.txt`).
- `custom_components/jbd_bms/`: Self-contained Home Assistant integration (HACS & ESPHome Bluetooth Proxy compatible).
- `doc/`: Protocol specifications ([JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf), [BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)).

### Roadmap
- [x] **CLI (`jbd-cli`)**: BLE (`bleak`) auto-discovery & UART fallback, flicker-free `-w` live monitor, full V19 + legacy `0x10`–`0x3F` EEPROM params, and 3-layer BLE password management.
- [x] **Home Assistant Integration (`custom_components/jbd_bms`)**: HACS support, ESPHome Bluetooth Proxy, configurable refresh & persistent/short connection modes, Basic Info, MOS switches, `0xAA` diagnostics, and `0xA2` SN.
- [ ] **MQTT Service (`mqtt/`)**: Standalone headless bridge daemon with Home Assistant MQTT Auto-Discovery for Linux/Armbian nodes.

---

### 1. CLI Tool (`cli/jbd-cli`)

#### Installation
**One-line install into `/opt/jbd_bms` (default, isolated `.venv` on PEP 668 systems):**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash
jbd-cli -a
```

**Lightweight install without `.venv` (for low-resource Linux / Armbian hosts; prefers `apt` `python3-bleak` / `python3-serial`, falls back to `--break-system-packages`):**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash -s -- --no-venv
```

**Manual install:**
```bash
python3 cli/install_deps.py          # Cross-platform (auto-handles PEP 668 .venv)
# Or Linux/macOS: ./cli/install_deps.sh
# Or manually: pip install -r cli/requirements.txt
```

#### Common Examples
```bash
jbd-cli                                        # Auto-scan & read basic status over BLE
jbd-cli -a                                     # Read all info (status, stats, params, SN)
jbd-cli -w 1                                   # Flicker-free live monitor (refresh every 1s)
jbd-cli -m AA:BB:CC:DD:EE:FF --password 111111 -a
jbd-cli --set-password 111111                  # Set 1st-level BLE password
jbd-cli --clear-password                       # Force-clear 1st-level BLE password
jbd-cli --uart -p /dev/ttyACM0 -a              # Fallback to UART TTL serial mode
```

#### CLI Options Reference

| Category | Flag | Description |
| :--- | :--- | :--- |
| **Connection & Auth** | `-m`, `--mac MAC` | Target BLE MAC (auto-scans first matching JBD BMS if omitted) |
| | `--adapter ADAPTER` | Linux Bluetooth adapter (default: `hci0`) |
| | `--scan` | Scan nearby JBD/Xiaoxiang BLE devices and exit |
| | `--retries N` | BLE connect retry limit (`0` = infinite; `-w` always retries infinitely) |
| | `--appkey KEY` | BLE AppKey (`0x15`, default `000000`, `''` to skip) |
| | `--password PW` | BLE 1st-level user password (`0x18`) |
| | `--second-password PW` | BLE 2nd-level password (`0x1B`, default `151683`, `''` to disable) |
| | `--set-password PW` | Set/change 6-digit BLE 1st-level password (`0x16`) |
| | `--clear-password` | Force-clear BLE 1st-level password via `0x1B` + `0x23` |
| | `--uart` / `-p PORT` / `-b BAUD` | Fallback to UART serial mode (default baud `9600`) |
| | `--wakeup` / `--callback-id HEX` | Send `0x00*4` wakeup prefix / 4-byte hex `callbackID` |
| **Read & Monitor** | *(default)* | Read Basic Info (`0x03`), Cell Voltages (`0x04`), HW Version (`0x05`), optional `0xF6` |
| | `-a`, `--read-all` | Read all info (Basic Info, `0xAA` stats, `0x10`–`0x3F` params, `0xA2` SN) |
| | `-w [SEC]`, `--watch [SEC]` | Flicker-free live monitor over persistent connection (default `2.0s`) |
| | `--read-gprs` | Read GPRS comprehensive info (`0x0F`) |
| | `--read-stats` | Read protection statistics (`0xAA`) |
| | `--read-res` / `--read-mos-test` | Read cell internal resistance (`0xF6`) / MOS test status (`0x0C`) |
| **Params & EEPROM** | `--read-params` | Read protection/config single registers (`0x10`–`0x3F`) |
| | `--read-reg REG` / `--write-reg REG VAL` | Read/write a single uint16 register in factory mode |
| | `--set-cap AH` / `--set-cycle-cap AH` | Set nominal capacity (`0x10`) / cycle capacity (`0x11`) |
| | `--read-f2` / `--set-f2 K=V ...` | Read/update `0xF2` protection parameter block |
| | `--read-f3` / `--set-f3 K=V ...` | Read/update `0xF3` system parameter block |
| | `--read-sn` / `--write-sn STR` | Read/write SN (`0xA2`, max 31 ASCII chars) |
| | `--read-custom` / `--write-custom V1 V2 V3` | Read/write 3 custom uint16 attributes (`0xF0`) |
| **MOS & Control** | `--mos {on,off,chg-off,dsg-off}` | Control Charge/Discharge MOS (`0xE1`), with `--mos-priority {user,operator}` |
| | `--test-mos {chg,dsg}` / `--force-balance` | Run MOS test (`0x0C`) / enter force balance mode (`0xF5`) |
| | `--test-edv MIN` / `--find-car {on,off}` | Auto EDV test (`0x0D`) / buzzer control (`0xF1`) |
| | `--clear-stats` / `--clear-alarm` | Clear protection statistics (`0x0B`) / active alarms (`0xE6`) |
| | `--reset-bms` / `--factory-reset` | Reboot BMS (`0x0E`) / restore factory defaults (`0x0A`) |
| | `--write-res ...` / `--set-correct-time` / `--set-report-interval` / `--set-chg-time` / `--set-dsg-time` | Write `0xF6` resistance, `0xF7`–`0xFB` timing & report settings |

---

### 2. Home Assistant Integration (`custom_components/jbd_bms`)

Works natively with **Home Assistant Bluetooth** and **ESPHome Bluetooth Proxy** (binds directly to your BMS MAC address—no repeated active scans during polling).

#### Installation
- **Via HACS (Recommended)**:
  1. Open **HACS** -> **Integrations** -> top-right menu `⋮` -> **Custom repositories**.
  2. Add repository URL `https://github.com/manors/JBD-BMS` and select category **Integration**.
  3. Search for **JBD BMS**, click **Download**, and restart Home Assistant.
- **Manual**:
  1. Copy `custom_components/jbd_bms/` into your Home Assistant `<config>/custom_components/jbd_bms/` directory.
  2. Restart Home Assistant.

#### Configuration & Entities
Go to **Settings -> Devices & Services -> Add Integration -> JBD BMS** (or accept auto-discovery):
- **Options**:
  - `Refresh Interval`: `1`–`3600` seconds (default `15s`).
  - `Connection Mode`: `Auto` (persistent when `< 15s`, short when `>= 15s`), `Persistent` (keep connected), or `Short` (disconnect after each poll).
  - `BLE AppKey` (default `000000`) & optional `1st-Level Password` (only needed if a password is set and you want to read `0xA2` SN).
- **Entities**:
  - **Sensors**: Total Voltage, Current, Power, SOC, Remaining/Nominal Capacity, Cycles, Min/Max/Delta Cell Voltage, per-cell voltages (`0x04`), per-NTC temperatures (`0x03`), Balancing Cells, Protection Status, Hardware Version (`0x05`), Serial Number (`0xA2`), BLE RSSI, and all 11 Protection Statistics (`0xAA`, diagnostic).
  - **Binary Sensors**: Protection Alarm, Balancing, Charge MOS State, Discharge MOS State.
  - **Switches**: Independent `Charge MOS` and `Discharge MOS` control (`0xE1`).

> **Tip for Linux `bt-proxy` users**: If using short-connection mode on `denvera/bt-proxy` (BlueZ), enable **active scanning** on the proxy (or choose **Persistent** mode in HA) so BlueZ does not expire temporary D-Bus device entries between polls.

---

### Protocol & BLE Password Architecture Notes
Built upon [JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf) (V19) and hardware reverse-engineering ([doc/BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)), covering V19 commands, legacy `0x10`–`0x3F` EEPROM registers (`04S080L4S80A` FW `V2.0`), and JBD's 3-layer BLE password model (`0x15` AppKey `000000`, `0x18` user password, and `0x1B` hardcoded factory backdoor `151683` required for `0x23` password clearing).

---

## 中文说明

面向 **嘉佰达（JBD / 小象）锂电保护板** 的工具集，包含跨平台 **命令行工具（`jbd-cli`）** 与支持 **ESPHome Bluetooth Proxy** 的 **Home Assistant 集成（`custom_components/jbd_bms`）**。

### 仓库目录结构
- `common/`：公共核心库（`protocol.py`、`transport.py`、`actions.py`、`cli.py`）。
- `cli/`：跨平台命令行工具（`jbd-cli`）与一键安装脚本（`install.sh`、`install_deps.py`、`install_deps.sh`、`requirements.txt`）。
- `custom_components/jbd_bms/`：独立的 Home Assistant 集成（支持 HACS 与 ESPHome Bluetooth Proxy）。
- `doc/`：协议文档（[JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf)、[BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)）。

### 路线图（Roadmap）
- [x] **命令行工具（`jbd-cli`）**：默认 BLE（`bleak`）自动发现 + UART 串口备用、无闪烁 `-w` 持续监控、完整 V19 + 经典 `0x10`–`0x3F` 参数读写、三层蓝牙密码管理。
- [x] **Home Assistant 集成（`custom_components/jbd_bms`）**：支持 HACS 与 ESPHome Bluetooth Proxy，UI 可配刷新周期与长/短连接、Basic Info、独立充放 MOS 开关、`0xAA` 保护统计诊断与 `0xA2` SN。
- [ ] **MQTT 服务（`mqtt/`）**：面向无头 Linux / Armbian 节点的独立常驻桥接服务，支持 Home Assistant MQTT 自动发现。

---

### 1. 命令行工具（`cli/jbd-cli`）

#### 安装方式
**一行命令在线安装到 `/opt/jbd_bms`（默认，PEP 668 系统自动创建 `.venv`）：**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash
jbd-cli -a
```

**轻量免 `venv` 安装（适合低配小主机 / Armbian；优先尝试 `apt` 安装 `python3-bleak` / `python3-serial`，否则回退 `--break-system-packages`）：**
```bash
curl -fsSL https://raw.githubusercontent.com/manors/JBD-BMS/main/cli/install.sh | bash -s -- --no-venv
```

**手动安装：**
```bash
python3 cli/install_deps.py          # 跨平台（遇到 PEP 668 自动建 .venv）
# 或 Linux/macOS: ./cli/install_deps.sh
# 或手动安装: pip install -r cli/requirements.txt
```

#### 常用命令示例
```bash
jbd-cli                                        # 默认蓝牙自动扫描并读取基本信息
jbd-cli -a                                     # 一次读取全部信息（状态、统计、参数、SN）
jbd-cli -w 1                                   # 无闪烁长连接持续监控（每秒刷新）
jbd-cli -m AA:BB:CC:DD:EE:FF --password 111111 -a
jbd-cli --set-password 111111                  # 设置蓝牙一级密码
jbd-cli --clear-password                       # 强行清除蓝牙一级密码
jbd-cli --uart -p /dev/ttyACM0 -a              # 备用 UART TTL 串口模式
```

#### CLI 参数说明

| 分类 | 参数 | 说明 |
| :--- | :--- | :--- |
| **连接与认证** | `-m`, `--mac MAC` | 指定蓝牙 MAC（省略时自动扫描并连接第一台保护板） |
| | `--adapter ADAPTER` | Linux 蓝牙适配器（默认 `hci0`） |
| | `--scan` | 扫描附近 JBD/小象蓝牙设备后退出 |
| | `--retries N` | 连接重试次数（`0` 为无限重试；`-w` 模式始终无限重试） |
| | `--appkey KEY` | BLE AppKey（`0x15`，默认 `000000`，传 `''` 跳过） |
| | `--password PW` | BLE 一级用户密码（`0x18`） |
| | `--second-password PW` | BLE 二级工厂密码（`0x1B`，默认 `151683`，传 `''` 禁用） |
| | `--set-password PW` | 设置/修改 6 位 BLE 一级密码（`0x16`） |
| | `--clear-password` | 通过 `0x1B` + `0x23` 强行清除一级密码 |
| | `--uart` / `-p PORT` / `-b BAUD` | 切换 UART 串口模式（默认波特率 `9600`） |
| | `--wakeup` / `--callback-id HEX` | 发送 `0x00*4` 唤醒前缀 / 4 字节 hex `callbackID` |
| **读取与监控** | *（无参数）* | 读取基本信息（`0x03`）、电芯电压（`0x04`）、硬件版本（`0x05`）及可选 `0xF6` |
| | `-a`, `--read-all` | 一次读取全部信息（基本信息、`0xAA` 统计、`0x10`–`0x3F` 参数、`0xA2` SN） |
| | `-w [SEC]`, `--watch [SEC]` | 单长连接无闪烁持续监控（默认 `2.0` 秒） |
| | `--read-gprs` / `--read-stats` | 读取 GPRS 综合信息（`0x0F`）/ 保护统计次数（`0xAA`） |
| | `--read-res` / `--read-mos-test` | 读取电芯内阻（`0xF6`）/ MOS 测试状态（`0x0C`） |
| **参数与寄存器** | `--read-params` | 读取全部单寄存器保护/配置参数（`0x10`–`0x3F`） |
| | `--read-reg REG` / `--write-reg REG VAL` | 工厂模式下读写单个 uint16 寄存器 |
| | `--set-cap AH` / `--set-cycle-cap AH` | 设置标称容量（`0x10`）/ 循环容量（`0x11`） |
| | `--read-f2` / `--set-f2 K=V ...` | 读写 `0xF2` 保护参数块 |
| | `--read-f3` / `--set-f3 K=V ...` | 读写 `0xF3` 系统参数块 |
| | `--read-sn` / `--write-sn STR` | 读写 SN 码（`0xA2`，最长 31 位 ASCII） |
| | `--read-custom` / `--write-custom V1 V2 V3` | 读写 3 个自定义属性（`0xF0`） |
| **MOS 与控制** | `--mos {on,off,chg-off,dsg-off}` | 独立控制充放电 MOS（`0xE1`），配合 `--mos-priority {user,operator}` |
| | `--test-mos {chg,dsg}` / `--force-balance` | MOS 测试（`0x0C`）/ 强制均衡模式（`0xF5`） |
| | `--test-edv MIN` / `--find-car {on,off}` | 自动 EDV 测试（`0x0D`）/ 寻车蜂鸣器控制（`0xF1`） |
| | `--clear-stats` / `--clear-alarm` | 清除保护统计次数（`0x0B`）/ 清除当前告警（`0xE6`） |
| | `--reset-bms` / `--factory-reset` | 重启保护板（`0x0E`）/ 恢复出厂参数（`0x0A`） |
| | `--write-res ...` / `--set-correct-time` / `--set-report-interval` / `--set-chg-time` / `--set-dsg-time` | 写入 `0xF6` 内阻及 `0xF7`–`0xFB` 上报/定时参数 |

---

### 2. Home Assistant 集成（`custom_components/jbd_bms`）

基于 Home Assistant 原生蓝牙架构开发，无缝兼容 **ESPHome Bluetooth Proxy** 与本地蓝牙适配器；绑定蓝牙 MAC，轮询期间不触发重复主动扫描。

#### 安装方式
- **通过 HACS 安装（推荐）**：
  1. 打开 **HACS** -> **集成** -> 右上角菜单 `⋮` -> **自定义存储库**。
  2. 添加仓库地址 `https://github.com/manors/JBD-BMS`，类别选择 **集成（Integration）**。
  3. 搜索 **JBD BMS** 并下载，完成后重启 Home Assistant。
- **手动安装**：
  1. 将仓库中的 `custom_components/jbd_bms/` 完整复制到 Home Assistant 配置目录 `<config>/custom_components/jbd_bms/`。
  2. 重启 Home Assistant。

#### 配置与实体说明
在 **设置 -> 设备与服务 -> 添加集成** 中搜索 **JBD BMS**（或等待蓝牙自动发现确认）：
- **UI 可配选项**：
  - **刷新周期**：`1`～`3600` 秒（默认 `15` 秒）。
  - **连接模式**：`自动`（`< 15` 秒长连接、`>= 15` 秒短连接）、`长连接`、`短连接`。
  - **BLE AppKey**（默认 `000000`）与可选 **一级密码**（仅当模块设密且需读取 `0xA2` SN 时填写）。
- **提供实体**：
  - **传感器**：总电压、电流、功率、SOC、剩余/标称容量、循环次数、最低/最高/压差、各串电芯电压（`0x04`）、各路 NTC 温度（`0x03`）、均衡状态、保护状态、硬件版本（`0x05`）、序列号 SN（`0xA2`）、BLE RSSI，以及 11 项 `0xAA` 保护统计诊断计数器。
  - **二元传感器**：保护告警、均衡中、充电 MOS 状态、放电 MOS 状态。
  - **开关**：`Charge MOS`、`Discharge MOS` 独立开关（`0xE1`）。

> **提示**：如果在 Linux 上使用 `denvera/bt-proxy` 搭配短连接模式，建议在 `bt-proxy` 侧开启 **Active Scanning**（或在 HA 集成选项中直接选用 **长连接**），避免 BlueZ 在两次轮询间隙清理 D-Bus 临时设备对象导致 `not found`。

---

### 协议文档与蓝牙密码说明
本项目以 [JBD_General_Protocol_V19_20220509.pdf](doc/JBD_General_Protocol_V19_20220509.pdf)（V19）为基础，并补齐了大量官方文档缺失内容（详见 [doc/BLE_PROTOCOL.md](doc/BLE_PROTOCOL.md)）：包括经典 `0x10`–`0x3F` 单寄存器参数表（已在 `04S080L4S80A` FW `V2.0` 实机验证），以及逆向确认的三层蓝牙密码机制（`0x15` AppKey `000000`、`0x18` 一级密码与 `0x1B` 固定工厂后门 `151683`）。

---

## License

This project is licensed under the [MIT License](LICENSE). / 本项目采用 [MIT License](LICENSE) 开源协议。
