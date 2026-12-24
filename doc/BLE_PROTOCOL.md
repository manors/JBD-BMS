# JBD / Xiaoxiang BMS Undocumented BLE & Legacy Register Protocol

This document records protocol details **missing from the official [JBD_General_Protocol_V19_20220509.pdf](JBD_General_Protocol_V19_20220509.pdf) (V19)**, obtained through reverse-engineering official APKs (`xiaoxiang.apk`, `JBDBMS_v2.1.3.apk`, `jbdbms-b-t215.02051613.apk`) and hardware verification on `04S080L4S80A` (FW `V2.0`) with `xiaoxiang BMS V9.0` BLE module.

---

## 1. BLE GATT Transport

- **Primary Passthrough Service**: `0000ff00-0000-1000-8000-00805f9b34fb`
  - **RX (Notify)**: `0000ff01-0000-1000-8000-00805f9b34fb` (BMS/BLE module -> Host, 20-byte MTU chunks)
  - **TX (Write)**: `0000ff02-0000-1000-8000-00805f9b34fb` (Host -> BMS/BLE module, chunked at 20 bytes)
  - *Note*: On BlueZ/`bleak` with `xiaoxiang BMS V9.0`, `ff02` requires default `WriteValue` (`response=True` in `bleak`, falling back to `False` only if `not permitted`) — forcing `response=False` drops packets.
- **Vendor Config Service**: `0000fa00-0000-1000-8000-00805f9b34fb` / `0000fa01-...` (present on `V9.0` modules).

---

## 2. `FF AA` BLE Module Private Protocol

All BLE module authentication and management commands use the `0xFF 0xAA` frame format (separate from `0xDD` BMS motherboard frames):

```text
+------+------+-----+-----+----------+-----+
| 0xFF | 0xAA | CMD | LEN | DATA ... | CHK |
+------+------+-----+-----+----------+-----+
CHK = sum(CMD, LEN, DATA...) & 0xFF
```

### Command Reference

| CMD | Direction / Purpose | Request Payload | Response / Status |
| :--- | :--- | :--- | :--- |
| `0x06` | Read BLE name *(newer modules)* | Empty (`FF AA 06 00 06`) | UTF-8 name bytes |
| `0x07` | Rename BLE *(newer modules)* | UTF-8 name bytes | `0x00` = OK |
| `0x14` | Read BLE module version | Empty (`FF AA 14 00 14`) | e.g. `09 00` (`V9.0`) |
| `0x15` | **Verify AppKey** | 6-byte ASCII (default `"000000"` -> `FF AA 15 06 30 30 30 30 30 30 3B`) | `0x00` = OK (locked); `0x02` = No password set; `0x01` = Invalid AppKey |
| `0x16` | **Set / Change 1st-level password** | 6-byte ASCII (e.g. `"111111"`) | `0x00` = OK |
| `0x17` | **Get 1-byte random challenge** | Empty (`FF AA 17 00 17`) | 1 byte `rand_b` |
| `0x18` | **Verify 1st-level password** | 6-byte `addPsw(rand_b, mac, psw)` | `0x00` = OK; `0x01` = Rejected |
| `0x19` | Change 1st-level password / broadcast | 6-byte password / `0x01` | `0x00` = OK |
| `0x1B` | **Verify 2nd-level password** | 6-byte `addPsw(rand_b, mac, psw)` (factory default `"151683"`) | `0x00` = OK; `0x01` = Rejected |
| `0x1D` / `0x24` | 3rd-level cloud password | Dynamic key from server | `0x00` = OK |
| `0x1E` | Clean AppKey | `0x01` (`FF AA 1E 01 01 20`) | `0x00` = OK |
| `0x1F` | Restore 2nd-level password | `0x01` (`FF AA 1F 01 01 21`) | `0x00` = OK |
| `0x20` | BLE module factory reset | `0x01` (`FF AA 20 01 01 22`) | `0x00` = OK |
| `0x23` | **Clear 1st-level password** | `0x01` (`FF AA 23 01 01 25`) | Empty (`FF AA 23 00 23`) / `0x00` = OK *(requires `0x1B` auth first)* |

### `addPsw(rand_b, mac, psw)` Obfuscation Algorithm (for `0x18` and `0x1B`)

1. Fetch 1-byte `rand_b` via `0x17`.
2. Split the 6-byte BLE MAC address `[m0..m5]` and 6-byte ASCII password `[p0..p5]`.
3. For each byte `i` in `0..5`:
   ```python
   out[i] = ((m[i] ^ p[i]) + rand_b) & 0xFF
   ```

---

## 3. Password Permission Matrix (Verified on `xiaoxiang BMS V9.0`)

| Auth Sequence | `0x03` Basic Read | `0x00=0x5678` Factory Mode | `0x23` Clear Password |
| :--- | :---: | :---: | :---: |
| No Auth *(when password set)* | Timeout | Timeout | — |
| `0x15` (`000000`) only | **OK** | Timeout | — |
| `0x18` (`111111`) only *(no `0x15`)* | Timeout | Timeout | — |
| `0x15` (`000000`) + `0x18` (`111111`) | **OK** | **OK** | Timeout *(denied)* |
| `0x15` (`000000`) + `0x1B` (`151683`) | **OK** | **OK** | **OK (`FF AA 23 00 23`)** |
| No password set (`0x15` returns `0x02`) | **OK** | **OK** | N/A |

---

## 4. Motherboard Clear Password (`0xDD 0x5A 0x09`)

In newer BMS motherboards where the password is stored on the BMS MCU rather than the BLE dongle (`BMSClearPasswdCMDEntity`), the app sends:
- `DD 5A 09 07 06 4A 31 42 32 44 34 FE 83 77` (`0x06` + ASCII `"J1B2D4"`).
- Legacy `V2.0` motherboards do not support `0x09`.

---

## 5. Legacy Single-Register EEPROM Map (`0x10`–`0x3F`)

The V19 PDF only documents `0x10`, `0x11`, and the V11+ `0xF2`/`0xF3` blocks. Older firmware (such as `V2.0`) exposes all configuration parameters via individual 16-bit big-endian registers in factory mode (`0x00=0x5678` -> read/write -> `0x01=0x0000` or `0x2828`):

- `0x10`–`0x11`: Nominal / Cycle capacity (`10 mAh`)
- `0x12`–`0x14`: Cell full / empty voltage (`mV`), self-discharge rate (`0.1%`)
- `0x15`: Production date (packed `(year-2000)<<9 | month<<5 | day`)
- `0x17`: Cycle count
- `0x18`–`0x1F`: Chg/Dsg OT/UT protect & release (`0.1 K`, `val - 2731` = °C)
- `0x20`–`0x23`: Pack OV/UV protect & release (`10 mV`)
- `0x24`–`0x27`: Cell OV/UV protect & release (`mV`)
- `0x28`–`0x29`: Chg/Dsg OC protect (`10 mA`, `0x29` signed)
- `0x2A`–`0x2B`: Balance start / delta (`mV`)
- `0x2C`–`0x2F`: Shunt resistor (`0.1 mΩ`), Function config, NTC config, Cell count
- `0x30`–`0x31`: FET/switch time (`s`), LED work time (`s`)
- `0x32`–`0x35`: OCV 80% / 60% / 40% / 20% voltages (`mV`)
- `0x36`–`0x39`: Hard cell OV/UV protect (`mV`), Hard OC/SC config (hex)
- `0x3A`–`0x3F`: Chg/Dsg temp, Pack V, Cell V, Chg/Dsg OC protection & release delays (high byte / low byte in seconds)
