# -*- coding: utf-8 -*-
"""High-level BMS read/write actions and live watch mode."""
from contextlib import redirect_stdout
import io
import struct
import sys
import time
from typing import Any, Dict, List

from .protocol import (
    FUNC_CONFIG_BITS,
    OCD_DELAY_MS,
    OCD_THRESH_MV_RSNS0,
    OCD_THRESH_MV_RSNS1,
    SCD_DELAY_US,
    SCD_THRESH_MV_RSNS0,
    SCD_THRESH_MV_RSNS1,
    SINGLE_PARAM_REGS,
    crc16_modbus,
    format_reg_value,
    format_status,
    make_cmd,
    parse_basic_info,
    parse_gprs_info,
    parse_param_block,
    parse_protect_stats,
)
from .transport import BleakBleTransport, factory_mode, send_and_recv


def read_single_params(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    with factory_mode(conn, wakeup=wakeup, callback_id=callback_id):
        print("\n========== JBD BMS Parameters (Single Registers) ==========")
        for reg, label, vtype in SINGLE_PARAM_REGS:
            res = send_and_recv(conn, make_cmd(0xA5, reg, callback_id=callback_id), timeout=0.4, callback_id=callback_id)
            val_str = format_reg_value(res[2], vtype) if (res and res[1] == 0x00 and res[2]) else f"[{format_status(res)}]"
            print(f"0x{reg:02X}  {label:<32}: {val_str}")


def show_gprs_info(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res = send_and_recv(conn, make_cmd(0xA5, 0x0F, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id)
    if not res or res[1] != 0x00:
        print(f"0x0F GPRS info failed: {format_status(res)}")
        return
    g = parse_gprs_info(res[2])
    print("\n========== JBD BMS GPRS Comprehensive Info (0x0F) ==========")
    print(f"Report Status : {', '.join(g['status_flags']) if g['status_flags'] else 'None'}")
    print(f"Voltage       : {g['total_v']:.2f} V  (Max: {g['max_cell']:.3f}V, Min: {g['min_cell']:.3f}V)")
    print(f"Current       : {g['current']:.2f} A  ({g['cur_state']})")
    print(f"Capacity      : {g['rem_cap']:.2f} / {g['full_cap']:.2f} Ah  ({g['rsoc']}%)")
    print(f"Cycles        : {g['cycles']}")
    print(f"MOS State     : CHG={'ON' if g['chg_mos'] else 'OFF'} | DSG={'ON' if g['dsg_mos'] else 'OFF'}")
    print(f"Balancing     : {g['balancing'] if g['balancing'] else 'None'}")
    print(f"Alarms        : {', '.join(g['protection']) if g['protection'] else 'Normal'}")
    print(f"NTC Temps     : {', '.join(f'{t} C' for t in g['temps'])}")
    if g["cells"]:
        print("Cell Volt     : " + " | ".join(f"C{i+1}: {v:.3f}V" for i, v in enumerate(g["cells"])))
    if g["recent_chg_cap"] is not None:
        print(f"Recent Chg    : {g['recent_chg_cap']:.2f} Ah | Runtime: {g['runtime_min']} min | Seq: {g['seq_no']}")
    if g["humidity"] is not None:
        print(f"Humidity      : {g['humidity']}%")


def show_protect_stats(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res_aa = send_and_recv(conn, make_cmd(0xA5, 0xAA, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id)
    if res_aa and res_aa[1] == 0x00:
        print("\n========== Protection Statistics (0xAA) ==========")
        for k, v in parse_protect_stats(res_aa[2]).items():
            print(f"{k:<28}: {v}")
    else:
        print(f"0xAA protection statistics failed: {format_status(res_aa)}")


def show_param_block(
    conn: Any, reg: int, fields: list, expected_len: int, title: str, wakeup: bool = False, callback_id: bytes = b""
) -> None:
    with factory_mode(conn, wakeup=wakeup, callback_id=callback_id):
        res = send_and_recv(conn, make_cmd(0xA5, reg, callback_id=callback_id), timeout=1.0, callback_id=callback_id)
        if not res or res[1] != 0x00:
            print(f"Read 0x{reg:02X} failed: {format_status(res)}")
            return
        parsed, crc_ok = parse_param_block(res[2], fields, expected_len)
        print(f"\n========== 0x{reg:02X} {title} (CRC: {'OK' if crc_ok else 'MISMATCH'}) ==========")
        for key, _off, fmt, scale, unit, desc in fields:
            v = parsed[key]
            v_str = f"0x{v:0{struct.calcsize(fmt)*2}X}" if scale == "hex" else f"{v} {unit}".strip()
            print(f"{key:<18} ({desc:<28}): {v_str}")
        if reg == 0xF2:
            scd, ocd = parsed["scd_cfg"], parsed["ocd_cfg"]
            rsns = (scd >> 7) & 1
            scd_mv = (SCD_THRESH_MV_RSNS1 if rsns else SCD_THRESH_MV_RSNS0)[scd & 0x07]
            ocd_mv = (OCD_THRESH_MV_RSNS1 if rsns else OCD_THRESH_MV_RSNS0)[ocd & 0x0F]
            print(f"  -> SCD decoded: RSNS={rsns}, delay={SCD_DELAY_US[(scd >> 3) & 0x03]} us, threshold={scd_mv} mV")
            print(f"  -> OCD decoded: delay={OCD_DELAY_MS[(ocd >> 4) & 0x07]} ms, threshold={ocd_mv} mV")
        elif reg == 0xF3:
            funcs = [name for bit, name in FUNC_CONFIG_BITS.items() if (parsed["func_cfg"] >> bit) & 1]
            ntcs = [i + 1 for i in range(16) if (parsed["ntc_cfg"] >> i) & 1]
            print(f"  -> Enabled funcs: {', '.join(funcs) if funcs else 'None'}")
            print(f"  -> Enabled NTCs : {ntcs}")


def write_param_block(
    conn: Any, reg: int, fields: list, expected_len: int, updates: List[str], wakeup: bool = False, callback_id: bytes = b""
) -> None:
    field_map = {f[0]: f for f in fields}
    parsed_updates: Dict[str, float] = {}
    for item in updates:
        if "=" not in item:
            print(f"Invalid key=value pair: {item}")
            return
        k, v_str = item.split("=", 1)
        if k not in field_map:
            print(f"Unknown 0x{reg:02X} field '{k}'. Valid keys: {', '.join(field_map)}")
            return
        parsed_updates[k] = float(int(v_str, 0)) if field_map[k][3] == "hex" else float(v_str)

    save_flag = [False]
    with factory_mode(conn, save_flag=save_flag, wakeup=wakeup, callback_id=callback_id):
        res = send_and_recv(conn, make_cmd(0xA5, reg, callback_id=callback_id), timeout=1.0, callback_id=callback_id)
        if not res or res[1] != 0x00 or len(res[2]) < expected_len:
            print(f"Read 0x{reg:02X} before write failed: {format_status(res)}")
            return
        buf = bytearray(res[2][: expected_len - 2])
        for k, v in parsed_updates.items():
            _, off, fmt, scale, _, _ = field_map[k]
            raw = int(round(v * 10.0 + 2731)) if scale == "temp" else (int(v) if scale == "hex" else int(round(v / scale)))
            enc = struct.pack(fmt, raw)
            buf[off : off + len(enc)] = enc
        payload = bytes(buf) + struct.pack(">H", crc16_modbus(bytes(buf)))
        wr = send_and_recv(conn, make_cmd(0x5A, reg, payload, callback_id), timeout=1.0, callback_id=callback_id)
        print(f"Write 0x{reg:02X} -> {format_status(wr)}")
        save_flag[0] = bool(wr and wr[1] == 0x00)


def show_all_status(
    conn: Any, wakeup: bool = False, callback_id: bytes = b"", include_f6: bool = True
) -> bool:
    """Print basic info, cell voltages, hardware version, and optional 0xF6 resistance. Returns True if 0xF6 responded."""
    res03 = send_and_recv(conn, make_cmd(0xA5, 0x03, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id)
    if not res03 or res03[1] != 0x00:
        print(f"Failed to read basic info (0x03): {format_status(res03)}")
        return False
    info = parse_basic_info(res03[2])

    res04 = send_and_recv(conn, make_cmd(0xA5, 0x04, callback_id=callback_id), timeout=1.0, callback_id=callback_id)
    cells = [struct.unpack(">H", res04[2][i : i + 2])[0] / 1000.0 for i in range(0, len(res04[2]), 2)] if (res04 and res04[1] == 0x00) else []

    res05 = send_and_recv(conn, make_cmd(0xA5, 0x05, callback_id=callback_id), timeout=1.0, callback_id=callback_id)
    hw_ver = res05[2].decode("ascii", errors="replace").strip("\x00 ") if (res05 and res05[1] == 0x00) else "Unknown"

    print("\n========== JBD BMS Basic Info (0x03/0x04/0x05) ==========")
    ver_extra = f" / {info['ver_str']}" if info["ver_str"] else ""
    print(f"Hardware  : {hw_ver}  (FW: {info['sw_ver']}{ver_extra}, Date: {info['prod_date']})")
    if isinstance(conn, BleakBleTransport) and conn.mac:
        rssi = conn.get_rssi()
        rssi_str = f"  (RSSI: {rssi} dBm)" if rssi is not None else ""
        print(f"BLE       : {conn.mac}{rssi_str}")
    print(f"Voltage   : {info['total_v']:.2f} V")
    print(f"Current   : {info['current']:.2f} A  ({info['power_w']:.2f} W)")
    print(f"Capacity  : {info['rem_cap']:.2f} / {info['nom_cap']:.2f} Ah  ({info['rsoc']}%)")
    print(f"Cycles    : {info['cycles']}")
    print(f"MOS State : CHG={'ON' if info['chg_mos'] else 'OFF'} | DSG={'ON' if info['dsg_mos'] else 'OFF'}")
    print(f"Balancing : {info['balancing'] if info['balancing'] else 'None'}")
    print(f"Alarms    : {', '.join(info['protection']) if info['protection'] else 'Normal (no alarms)'}")
    hum_str = f" | Humidity: {info['humidity']}%" if info["humidity"] is not None else ""
    print(f"NTC Temps : {', '.join(f'{t} C' for t in info['temps'])}{hum_str}")

    if cells:
        print("Cell Volt : " + " | ".join(f"C{i+1}: {v:.3f}V" for i, v in enumerate(cells)))
        print(f"Max Delta : {(max(cells) - min(cells)) * 1000:.0f} mV")

    if not include_f6:
        return False
    res_f6 = send_and_recv(conn, make_cmd(0xA5, 0xF6, callback_id=callback_id), timeout=1.0, callback_id=callback_id, retries=1)
    if res_f6 and res_f6[1] == 0x00 and res_f6[2]:
        res_vals = [struct.unpack(">h", res_f6[2][i : i + 2])[0] / 10.0 for i in range(0, min(len(res_f6[2]), info["cell_count"] * 2), 2)]
        print("\n========== Cell Internal Resistance (0xF6) ==========")
        print(" | ".join(f"C{i+1}: {r:.1f}mOhm" for i, r in enumerate(res_vals)))
        return True
    return False


def watch_status(
    conn: Any, interval: float, use_gprs: bool = False, wakeup: bool = False, callback_id: bytes = b""
) -> None:
    """Stream the first frame immediately, then double-buffer refreshes on TTY without flicker."""
    is_tty = sys.stdout.isatty()
    include_f6 = True
    first = True

    def _render_once(is_first: bool) -> None:
        nonlocal include_f6
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Refresh every {interval}s (Ctrl+C to stop)", flush=is_first)
        try:
            if use_gprs:
                show_gprs_info(conn, wakeup=wakeup and is_first, callback_id=callback_id)
            else:
                f6_ok = show_all_status(conn, wakeup=wakeup and is_first, callback_id=callback_id, include_f6=include_f6)
                if is_first and not f6_ok:
                    include_f6 = False
        except Exception as exc:
            print(f"\nConnection/read error: {exc} (retrying...)", flush=is_first)

    if is_tty:
        sys.stdout.write("\033[?25l\033[2J\033[H")
        sys.stdout.flush()
    try:
        while True:
            if first or not is_tty:
                _render_once(first)
                first = False
            else:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    _render_once(False)
                lines = [f"{line}\033[K" for line in buf.getvalue().splitlines()]
                sys.stdout.write("\033[H" + "\n".join(lines) + "\n\033[J")
                sys.stdout.flush()
            time.sleep(max(interval, 0.1))
    finally:
        if is_tty:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()


def show_sn(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    with factory_mode(conn, wakeup=wakeup, callback_id=callback_id):
        r = send_and_recv(conn, make_cmd(0xA5, 0xA2, callback_id=callback_id), callback_id=callback_id)
        if r and r[1] == 0x00 and r[2]:
            sn_str = r[2][1 : 1 + r[2][0]].decode("ascii", errors="replace")
            print(f"SN: {sn_str}")
        else:
            print(f"Read SN (0xA2) -> {format_status(r)}")


def read_all_info(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    show_all_status(conn, wakeup=wakeup, callback_id=callback_id)
    show_protect_stats(conn, wakeup=False, callback_id=callback_id)
    read_single_params(conn, wakeup=False, callback_id=callback_id)
    print()
    show_sn(conn, wakeup=False, callback_id=callback_id)


def run_write_cmd(conn: Any, reg: int, payload: bytes, label: str, wakeup: bool = False, callback_id: bytes = b"", timeout: float = 0.6) -> None:
    r = send_and_recv(conn, make_cmd(0x5A, reg, payload, callback_id), timeout=timeout, wakeup=wakeup, callback_id=callback_id)
    print(f"{label} -> {format_status(r)}")
