#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import serial

DEFAULT_PORT = "/dev/ttyACM0"
DEFAULT_BAUD = 9600

STATUS_CODES = {
    0x00: "OK",
    0x80: "Unsupported command (0x80)",
    0x81: "Invalid operation / factory mode or precondition error (0x81)",
    0x82: "Checksum error (0x82)",
}

# 0x03 / 0x0F Protection status flags (V19)
PROTECTION_FLAGS = {
    0: "Cell overvoltage",
    1: "Cell undervoltage",
    2: "Pack overvoltage",
    3: "Pack undervoltage",
    4: "Charge over-temperature",
    5: "Charge under-temperature",
    6: "Discharge over-temperature",
    7: "Discharge under-temperature",
    8: "Charge overcurrent",
    9: "Discharge overcurrent",
    10: "Short circuit",
    11: "Front-end IC error",
    12: "Software lock MOS",
    13: "Charge MOS breakdown",
    14: "Discharge MOS breakdown",
    15: "FET over-temperature",
}

# 0x0F GPRS report status flags (BYTE4)
GPRS_STATUS_FLAGS = {
    0: "Low capacity alarm (5%/10%)",
    1: "Normal protection report",
    2: "NTC disconnected/shorted",
    3: "Balance wire disconnected",
    4: "Severe overcharge",
    5: "Severe overdischarge",
    6: "Invalid/missing parameters",
    7: "MOS damaged",
}

GPRS_CURRENT_STATES = {
    1: "Idle -> Discharge",
    2: "Startup overcurrent (deprecated)",
    3: "Discharging",
    4: "Charge -> Idle",
    5: "Idle 200s report",
    6: "Idle -> Charge",
    7: "Charging",
    8: "Idle 1h report (deprecated)",
    9: "Discharge -> Idle",
    10: "Low voltage GPS shutdown",
}

MOS_TEST_STATES = {
    0: "Not tested",
    1: "OK",
    2: "NG (MOS may be damaged)",
    3: "Timeout (no load current)",
}

# 0xF3 Function config bits (BYTE0~1)
FUNC_CONFIG_BITS = {
    0: "Weak switch",
    1: "Short-circuit load detect",
    2: "Balance enable",
    3: "Charge balance",
    4: "LED enable",
    5: "LED count",
    6: "FCC limit",
    7: "RTC enable",
    8: "Charge handshake",
    9: "GPS enable",
    10: "Buzzer enable",
}

# 0xAA Protection statistics (12 items, 2 bytes big-endian each)
PROTECT_STAT_NAMES = [
    "Short circuit count",
    "Charge overcurrent count",
    "Discharge overcurrent count",
    "Cell overvoltage count",
    "Cell undervoltage count",
    "Charge over-temp count",
    "Charge under-temp count",
    "Discharge over-temp count",
    "Discharge under-temp count",
    "Pack overvoltage count",
    "Pack undervoltage count",
    "System reset count",
]

# Legacy single-register parameter map (for firmware without 0xF2/0xF3)
# value_type: "cap" (10mAh->Ah), "pack_v" (10mV->V), "mv" (mV), "temp" (0.1K->C),
#             "chg_i" (10mA->A), "dsg_i" (signed 10mA->A), "raw" (unsigned int),
#             "hex" (hex), "date" (packed Y/M/D), "delay_pair" (hi/lo byte seconds)
SINGLE_PARAM_REGS = [
    (0x10, "Nominal capacity (Ah)", "cap"),
    (0x11, "Cycle capacity (Ah)", "cap"),
    (0x12, "Cell full voltage (mV)", "mv"),
    (0x13, "Cell empty voltage (mV)", "mv"),
    (0x14, "Self-discharge rate (0.1%)", "raw"),
    (0x15, "Production date", "date"),
    (0x17, "Cycle count", "raw"),
    (0x18, "Chg OT protect (C)", "temp"),
    (0x19, "Chg OT release (C)", "temp"),
    (0x1A, "Chg UT protect (C)", "temp"),
    (0x1B, "Chg UT release (C)", "temp"),
    (0x1C, "Dsg OT protect (C)", "temp"),
    (0x1D, "Dsg OT release (C)", "temp"),
    (0x1E, "Dsg UT protect (C)", "temp"),
    (0x1F, "Dsg UT release (C)", "temp"),
    (0x20, "Pack OV protect (V)", "pack_v"),
    (0x21, "Pack OV release (V)", "pack_v"),
    (0x22, "Pack UV protect (V)", "pack_v"),
    (0x23, "Pack UV release (V)", "pack_v"),
    (0x24, "Cell OV protect (mV)", "mv"),
    (0x25, "Cell OV release (mV)", "mv"),
    (0x26, "Cell UV protect (mV)", "mv"),
    (0x27, "Cell UV release (mV)", "mv"),
    (0x28, "Chg OC protect (A)", "chg_i"),
    (0x29, "Dsg OC protect (A)", "dsg_i"),
    (0x2A, "Balance start (mV)", "mv"),
    (0x2B, "Balance delta (mV)", "mv"),
    (0x2C, "Shunt resistor (0.1mOhm)", "raw"),
    (0x2D, "Function config", "hex"),
    (0x2E, "NTC config", "hex"),
    (0x2F, "Cell count", "raw"),
    (0x30, "FET / switch time (s)", "raw"),
    (0x31, "LED work time (s)", "raw"),
    (0x32, "OCV 80% voltage (mV)", "mv"),
    (0x33, "OCV 60% voltage (mV)", "mv"),
    (0x34, "OCV 40% voltage (mV)", "mv"),
    (0x35, "OCV 20% voltage (mV)", "mv"),
    (0x36, "Hard cell OV protect (mV)", "mv"),
    (0x37, "Hard cell UV protect (mV)", "mv"),
    (0x38, "Hard Chg/Dsg OC cfg", "hex"),
    (0x39, "Hard SC / release cfg", "hex"),
    (0x3A, "Chg UT/OT delay (s)", "delay_pair"),
    (0x3B, "Dsg UT/OT delay (s)", "delay_pair"),
    (0x3C, "Pack UV/OV delay (s)", "delay_pair"),
    (0x3D, "Cell UV/OV delay (s)", "delay_pair"),
    (0x3E, "Chg OC delay/rel (s)", "delay_pair"),
    (0x3F, "Dsg OC delay/rel (s)", "delay_pair"),
]

# 0xF2 Parameter Block (51 data bytes + 2 CRC16 bytes = 53 bytes)
# Tuple: (key, offset, fmt, scale, unit, desc)
F2_FIELDS = [
    ("cell_ov_prot", 0, ">H", 1, "mV", "Cell OV protect"),
    ("cell_ov_rel", 2, ">H", 1, "mV", "Cell OV release"),
    ("cell_uv_prot", 4, ">H", 1, "mV", "Cell UV protect"),
    ("cell_uv_rel", 6, ">H", 1, "mV", "Cell UV release"),
    ("pack_ov_prot", 8, ">H", 0.01, "V", "Pack OV protect (10mV)"),
    ("pack_ov_rel", 10, ">H", 0.01, "V", "Pack OV release (10mV)"),
    ("pack_uv_prot", 12, ">H", 0.01, "V", "Pack UV protect (10mV)"),
    ("pack_uv_rel", 14, ">H", 0.01, "V", "Pack UV release (10mV)"),
    ("cell_ov_delay", 16, "B", 1, "s", "Cell OV delay"),
    ("cell_uv_delay", 17, "B", 1, "s", "Cell UV delay"),
    ("pack_ov_delay", 18, "B", 1, "s", "Pack OV delay"),
    ("pack_uv_delay", 19, "B", 1, "s", "Pack UV delay"),
    ("chg_ot_prot", 20, ">H", "temp", "C", "Chg OT protect"),
    ("chg_ot_rel", 22, ">H", "temp", "C", "Chg OT release"),
    ("chg_ut_prot", 24, ">H", "temp", "C", "Chg UT protect"),
    ("chg_ut_rel", 26, ">H", "temp", "C", "Chg UT release"),
    ("dsg_ot_prot", 28, ">H", "temp", "C", "Dsg OT protect"),
    ("dsg_ot_rel", 30, ">H", "temp", "C", "Dsg OT release"),
    ("dsg_ut_prot", 32, ">H", "temp", "C", "Dsg UT protect"),
    ("dsg_ut_rel", 34, ">H", "temp", "C", "Dsg UT release"),
    ("chg_ot_delay", 36, "B", 1, "s", "Chg OT delay"),
    ("chg_ut_delay", 37, "B", 1, "s", "Chg UT delay"),
    ("dsg_ot_delay", 38, "B", 1, "s", "Dsg OT delay"),
    ("dsg_ut_delay", 39, "B", 1, "s", "Dsg UT delay"),
    ("chg_oc_prot", 40, ">H", 0.01, "A", "Chg OC protect (10mA)"),
    ("chg_oc_delay", 42, "B", 1, "s", "Chg OC delay"),
    ("chg_oc_rel_delay", 43, "B", 1, "s", "Chg OC release delay"),
    ("dsg_oc_prot", 44, ">h", 0.01, "A", "Dsg OC protect (signed 10mA)"),
    ("dsg_oc_delay", 46, "B", 1, "s", "Dsg OC delay"),
    ("dsg_oc_rel_delay", 47, "B", 1, "s", "Dsg OC release delay"),
    ("scd_cfg", 48, "B", "hex", "", "Short circuit protect & delay"),
    ("ocd_cfg", 49, "B", "hex", "", "HW overcurrent protect & delay"),
    ("scd_rel_time", 50, "B", 1, "s", "Short circuit release time"),
]

# 0xF3 Parameter Block (50 data bytes + 2 CRC16 bytes = 52 bytes)
F3_FIELDS = [
    ("func_cfg", 0, ">H", "hex", "", "Function config"),
    ("ntc_cfg", 2, ">H", "hex", "", "NTC config"),
    ("cell_count", 4, ">H", 1, "", "Cell count"),
    ("shunt_mohm", 6, ">H", 0.1, "mOhm", "Shunt resistor (0.1mOhm)"),
    ("bal_start", 8, ">H", 1, "mV", "Balance start voltage"),
    ("bal_delta", 10, ">H", 1, "mV", "Balance delta"),
    ("gps_off_v", 12, ">H", 1, "mV", "GPS shutdown voltage"),
    ("gps_off_delay", 14, ">H", 1, "s", "GPS shutdown delay"),
    ("switch_time", 16, ">H", 1, "s", "Switch time"),
    ("led_time", 18, ">H", 1, "s", "LED work time"),
    ("nom_cap", 20, ">H", 0.01, "Ah", "Nominal capacity (10mAh)"),
    ("cycle_cap", 22, ">H", 0.01, "Ah", "Cycle capacity (10mAh)"),
    ("cell_full_v", 24, ">H", 1, "mV", "Cell full voltage"),
    ("cell_empty_v", 26, ">H", 1, "mV", "Cell empty voltage"),
    ("self_dsg_rate", 28, ">H", 0.1, "%", "Self-discharge rate (0.1%)"),
    ("ocv_100", 30, ">H", 1, "mV", "100% OCV"),
    ("ocv_90", 32, ">H", 1, "mV", "90% OCV"),
    ("ocv_80", 34, ">H", 1, "mV", "80% OCV"),
    ("ocv_70", 36, ">H", 1, "mV", "70% OCV"),
    ("ocv_60", 38, ">H", 1, "mV", "60% OCV"),
    ("ocv_50", 40, ">H", 1, "mV", "50% OCV"),
    ("ocv_40", 42, ">H", 1, "mV", "40% OCV"),
    ("ocv_30", 44, ">H", 1, "mV", "30% OCV"),
    ("ocv_20", 46, ">H", 1, "mV", "20% OCV"),
    ("ocv_10", 48, ">H", 1, "mV", "10% OCV"),
]

SCD_DELAY_US = {0: 70, 1: 100, 2: 200, 3: 400}
SCD_THRESH_MV_RSNS0 = {0: 22, 1: 33, 2: 44, 3: 56, 4: 67, 5: 78, 6: 89, 7: 100}
SCD_THRESH_MV_RSNS1 = {0: 44, 1: 67, 2: 89, 3: 111, 4: 133, 5: 155, 6: 178, 7: 200}
OCD_DELAY_MS = {0: 8, 1: 20, 2: 40, 3: 80, 4: 160, 5: 320, 6: 640, 7: 1280}
OCD_THRESH_MV_RSNS0 = {
    0: 8, 1: 11, 2: 14, 3: 17, 4: 19, 5: 22, 6: 25, 7: 28,
    8: 31, 9: 33, 10: 36, 11: 39, 12: 42, 13: 44, 14: 47, 15: 50,
}
OCD_THRESH_MV_RSNS1 = {
    0: 17, 1: 22, 2: 28, 3: 33, 4: 39, 5: 44, 6: 50, 7: 56,
    8: 61, 9: 67, 10: 72, 11: 78, 12: 83, 13: 89, 14: 94, 15: 100,
}


def crc16_modbus(data: bytes) -> int:
    """Modbus CRC-16 (poly 0xA001, init 0xFFFF) as specified in V19 section 7.11."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def format_status(res: Optional[Tuple[int, int, bytes]]) -> str:
    if res is None:
        return "NO RESPONSE (timeout)"
    status = res[1]
    return STATUS_CODES.get(status, f"ERR 0x{status:02X}")


def make_cmd(rw: int, reg: int, data: bytes = b"", callback_id: bytes = b"") -> bytes:
    """Build a JBD frame. rw: 0xA5=read, 0x5A=write. Optional 4-byte callback_id."""
    if callback_id and len(callback_id) != 4:
        raise ValueError("callback_id must be exactly 4 bytes")
    body = bytes([reg, len(data)]) + data
    chk = (0x10000 - sum(body)) & 0xFFFF
    return bytes([0xDD, rw]) + body + struct.pack(">H", chk) + bytes([0x77]) + callback_id


def send_and_recv(
    ser: serial.Serial,
    cmd: bytes,
    timeout: float = 0.6,
    wakeup: bool = False,
    callback_id: bytes = b"",
) -> Optional[Tuple[int, int, bytes]]:
    """Send command and return (cmd_id, status, payload) or None on timeout."""
    ser.reset_input_buffer()
    if wakeup:
        ser.write(b"\x00\x00\x00\x00")
        time.sleep(0.1)
    ser.write(cmd)

    cb_len = len(callback_id)
    deadline = time.time() + timeout
    buf = bytearray()
    while time.time() < deadline:
        chunk = ser.read(ser.in_waiting or 1)
        if not chunk:
            continue
        buf.extend(chunk)

        while buf and buf[0] != 0xDD:
            buf.pop(0)

        if len(buf) >= 4:
            data_len = buf[3]
            frame_len = 4 + data_len + 2 + 1 + cb_len
            if len(buf) >= frame_len:
                frame = bytes(buf[:frame_len])
                stop_idx = 4 + data_len + 2
                if frame[stop_idx] != 0x77:
                    buf.pop(0)
                    continue

                cmd_id = frame[1]
                status = frame[2]
                payload = frame[4 : 4 + data_len]
                chk_recv = struct.unpack(">H", frame[4 + data_len : 4 + data_len + 2])[0]
                chk_calc = (0x10000 - sum(frame[2 : 4 + data_len])) & 0xFFFF
                if chk_recv != chk_calc:
                    buf.pop(0)
                    continue
                if cb_len and frame[stop_idx + 1 :] != callback_id:
                    buf.pop(0)
                    continue
                return cmd_id, status, payload
    return None


def enter_factory(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> bool:
    res = send_and_recv(
        ser, make_cmd(0x5A, 0x00, b"\x56\x78", callback_id), wakeup=wakeup, callback_id=callback_id
    )
    return bool(res and res[1] == 0x00)


def exit_factory(
    ser: serial.Serial, save: bool = False, wakeup: bool = False, callback_id: bytes = b""
) -> bool:
    data = b"\x28\x28" if save else b"\x00\x00"
    res = send_and_recv(
        ser, make_cmd(0x5A, 0x01, data, callback_id), wakeup=wakeup, callback_id=callback_id
    )
    return bool(res and res[1] == 0x00)


def format_reg_value(raw_bytes: bytes, value_type: str) -> str:
    if len(raw_bytes) < 2:
        return raw_bytes.hex(" ").upper()
    u16 = struct.unpack(">H", raw_bytes[:2])[0]
    s16 = struct.unpack(">h", raw_bytes[:2])[0]
    if value_type == "cap":
        return f"{u16 / 100.0:.2f}"
    if value_type == "pack_v":
        return f"{u16 / 100.0:.2f}"
    if value_type == "mv":
        return f"{u16}"
    if value_type == "temp":
        return f"{(u16 - 2731) / 10.0:.1f}"
    if value_type == "chg_i":
        return f"{u16 / 100.0:.2f}"
    if value_type == "dsg_i":
        return f"{abs(s16) / 100.0:.2f}"
    if value_type == "hex":
        return f"0x{u16:04X}"
    if value_type == "date":
        year = ((u16 >> 9) & 0x7F) + 2000
        month = (u16 >> 5) & 0x0F
        day = u16 & 0x1F
        return f"{year}-{month:02d}-{day:02d} (0x{u16:04X})"
    if value_type == "delay_pair":
        return f"{(u16 >> 8) & 0xFF}s / {u16 & 0xFF}s (0x{u16:04X})"
    return f"{u16}"


def read_single_params(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    if not enter_factory(ser, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        return
    try:
        print("\n========== JBD BMS Parameters (Single Registers) ==========")
        for reg, label, vtype in SINGLE_PARAM_REGS:
            res = send_and_recv(
                ser, make_cmd(0xA5, reg, callback_id=callback_id), timeout=0.4, callback_id=callback_id
            )
            if res and res[1] == 0x00 and res[2]:
                val_str = format_reg_value(res[2], vtype)
                print(f"0x{reg:02X}  {label:<32}: {val_str}")
            else:
                print(f"0x{reg:02X}  {label:<32}: [{format_status(res)}]")
    finally:
        exit_factory(ser, save=False, callback_id=callback_id)


def parse_basic_info(data: bytes) -> Dict[str, Any]:
    total_v = struct.unpack(">H", data[0:2])[0] / 100.0
    current = struct.unpack(">h", data[2:4])[0] / 100.0
    rem_cap = struct.unpack(">H", data[4:6])[0] / 100.0
    nom_cap = struct.unpack(">H", data[6:8])[0] / 100.0
    cycles = struct.unpack(">H", data[8:10])[0]

    prod_raw = struct.unpack(">H", data[10:12])[0]
    year = ((prod_raw >> 9) & 0x7F) + 2000
    month = (prod_raw >> 5) & 0x0F
    day = prod_raw & 0x1F

    bal_low = struct.unpack(">H", data[12:14])[0]
    bal_high = struct.unpack(">H", data[14:16])[0]
    bal_mask = (bal_high << 16) | bal_low
    balancing = [i + 1 for i in range(32) if (bal_mask >> i) & 1]

    prot_raw = struct.unpack(">H", data[16:18])[0]
    prot_active = [name for bit, name in PROTECTION_FLAGS.items() if (prot_raw >> bit) & 1]

    sw_ver = f"V{data[18] >> 4}.{data[18] & 0x0F}"
    rsoc = data[19]
    mos_raw = data[20]
    cell_count = data[21]
    ntc_count = data[22]

    temps: List[float] = []
    offset = 23
    for _ in range(ntc_count):
        if offset + 2 <= len(data):
            raw_t = struct.unpack(">H", data[offset : offset + 2])[0]
            temps.append(round((raw_t - 2731) / 10.0, 1))
            offset += 2

    humidity = data[offset] if offset < len(data) else None
    offset += 1
    ver_str = (
        data[offset : offset + 13].decode("ascii", errors="ignore").strip("\x00 ")
        if offset + 13 <= len(data)
        else ""
    )

    return {
        "total_v": total_v,
        "current": current,
        "power_w": round(total_v * current, 2),
        "rem_cap": rem_cap,
        "nom_cap": nom_cap,
        "rsoc": rsoc,
        "cycles": cycles,
        "prod_date": f"{year}-{month:02d}-{day:02d}",
        "balancing": balancing,
        "protection": prot_active,
        "sw_ver": sw_ver,
        "ver_str": ver_str,
        "chg_mos": bool(mos_raw & 0x01),
        "dsg_mos": bool(mos_raw & 0x02),
        "cell_count": cell_count,
        "temps": temps,
        "humidity": humidity,
    }


def parse_gprs_info(data: bytes) -> Dict[str, Any]:
    """Parse 0x0F GPRS comprehensive report payload (Section 6)."""
    status_byte = data[0]
    status_flags = [name for bit, name in GPRS_STATUS_FLAGS.items() if (status_byte >> bit) & 1]
    total_v = struct.unpack(">H", data[1:3])[0] / 100.0
    current = struct.unpack(">h", data[3:5])[0] / 100.0
    rsoc = data[5]
    rem_cap = struct.unpack(">H", data[6:8])[0] / 100.0
    full_cap = struct.unpack(">H", data[8:10])[0] / 100.0
    prot_raw = struct.unpack(">H", data[10:12])[0]
    prot_active = [name for bit, name in PROTECTION_FLAGS.items() if (prot_raw >> bit) & 1]
    max_cell = struct.unpack(">H", data[12:14])[0] / 1000.0
    min_cell = struct.unpack(">H", data[14:16])[0] / 1000.0
    bal_low = struct.unpack(">H", data[16:18])[0]
    bal_high = struct.unpack(">H", data[18:20])[0]
    bal_mask = (bal_high << 16) | bal_low
    balancing = [i + 1 for i in range(32) if (bal_mask >> i) & 1]
    cycles = struct.unpack(">H", data[20:22])[0]
    mos_raw = data[22]
    ntc_count = data[23]

    offset = 24
    temps: List[float] = []
    for _ in range(ntc_count):
        if offset + 2 <= len(data):
            raw_t = struct.unpack(">H", data[offset : offset + 2])[0]
            temps.append(round((raw_t - 2731) / 10.0, 1))
            offset += 2

    cell_count = data[offset] if offset < len(data) else 0
    offset += 1
    cells: List[float] = []
    for _ in range(cell_count):
        if offset + 2 <= len(data):
            cells.append(struct.unpack(">H", data[offset : offset + 2])[0] / 1000.0)
            offset += 2

    cur_state_code = data[offset] if offset < len(data) else None
    offset += 1
    recent_chg_cap = (
        struct.unpack(">H", data[offset : offset + 2])[0] / 100.0
        if offset + 2 <= len(data)
        else None
    )
    offset += 2
    runtime_min = (
        struct.unpack(">H", data[offset : offset + 2])[0]
        if offset + 2 <= len(data)
        else None
    )
    offset += 2
    seq_no = (
        struct.unpack(">H", data[offset : offset + 2])[0]
        if offset + 2 <= len(data)
        else None
    )
    offset += 2
    humidity = data[offset] if offset < len(data) else None

    return {
        "status_flags": status_flags,
        "total_v": total_v,
        "current": current,
        "rsoc": rsoc,
        "rem_cap": rem_cap,
        "full_cap": full_cap,
        "protection": prot_active,
        "max_cell": max_cell,
        "min_cell": min_cell,
        "balancing": balancing,
        "cycles": cycles,
        "chg_mos": bool(mos_raw & 0x01),
        "dsg_mos": bool(mos_raw & 0x02),
        "temps": temps,
        "cells": cells,
        "cur_state_code": cur_state_code,
        "cur_state": GPRS_CURRENT_STATES.get(cur_state_code, f"Code {cur_state_code}")
        if cur_state_code is not None
        else None,
        "recent_chg_cap": recent_chg_cap,
        "runtime_min": runtime_min,
        "seq_no": seq_no,
        "humidity": humidity,
    }


def show_gprs_info(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res = send_and_recv(
        ser, make_cmd(0xA5, 0x0F, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id
    )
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


def parse_protect_stats(data: bytes) -> Dict[str, int]:
    stats: Dict[str, int] = {}
    for i, name in enumerate(PROTECT_STAT_NAMES):
        off = i * 2
        if off + 2 <= len(data):
            stats[name] = struct.unpack(">H", data[off : off + 2])[0]
    return stats


def show_protect_stats(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res_aa = send_and_recv(
        ser, make_cmd(0xA5, 0xAA, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id
    )
    if res_aa and res_aa[1] == 0x00:
        stats = parse_protect_stats(res_aa[2])
        print("\n========== Protection Statistics (0xAA) ==========")
        for k, v in stats.items():
            print(f"{k:<28}: {v}")
    else:
        print(f"0xAA protection statistics failed: {format_status(res_aa)}")


def _decode_block_value(raw_bytes: bytes, fmt: str, scale: Any) -> Any:
    val = struct.unpack(fmt, raw_bytes)[0]
    if scale == "temp":
        return round((val - 2731) / 10.0, 1)
    if scale == "hex":
        return val
    if scale == 1:
        return val
    return round(val * scale, 4)


def _encode_block_value(val: float, fmt: str, scale: Any) -> bytes:
    if scale == "temp":
        raw = int(round(val * 10.0 + 2731))
    elif scale == "hex":
        raw = int(val)
    elif scale == 1:
        raw = int(round(val))
    else:
        raw = int(round(val / scale))
    return struct.pack(fmt, raw)


def parse_param_block(data: bytes, fields: list, expected_len: int) -> Tuple[Dict[str, Any], bool]:
    if len(data) < expected_len:
        raise ValueError(f"Expected {expected_len} bytes, got {len(data)}")
    body = data[: expected_len - 2]
    crc_recv = struct.unpack(">H", data[expected_len - 2 : expected_len])[0]
    crc_ok = crc_recv == crc16_modbus(body)
    parsed: Dict[str, Any] = {}
    for key, off, fmt, scale, _unit, _desc in fields:
        size = struct.calcsize(fmt)
        parsed[key] = _decode_block_value(data[off : off + size], fmt, scale)
    return parsed, crc_ok


def show_f2_params(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    if not enter_factory(ser, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        return
    try:
        res = send_and_recv(
            ser, make_cmd(0xA5, 0xF2, callback_id=callback_id), timeout=1.0, callback_id=callback_id
        )
        if not res or res[1] != 0x00:
            print(f"Read 0xF2 failed: {format_status(res)}")
            return
        parsed, crc_ok = parse_param_block(res[2], F2_FIELDS, 53)
        print(f"\n========== 0xF2 Protection Parameters (CRC: {'OK' if crc_ok else 'MISMATCH'}) ==========")
        for key, _off, _fmt, scale, unit, desc in F2_FIELDS:
            v = parsed[key]
            v_str = f"0x{v:02X}" if scale == "hex" else f"{v} {unit}".strip()
            print(f"{key:<18} ({desc:<28}): {v_str}")
        scd = parsed["scd_cfg"]
        rsns = (scd >> 7) & 1
        scd_d = (scd >> 3) & 0x03
        scd_t = scd & 0x07
        scd_mv = (SCD_THRESH_MV_RSNS1 if rsns else SCD_THRESH_MV_RSNS0)[scd_t]
        ocd = parsed["ocd_cfg"]
        ocd_d = (ocd >> 4) & 0x07
        ocd_t = ocd & 0x0F
        ocd_mv = (OCD_THRESH_MV_RSNS1 if rsns else OCD_THRESH_MV_RSNS0)[ocd_t]
        print(f"  -> SCD decoded: RSNS={rsns}, delay={SCD_DELAY_US[scd_d]} us, threshold={scd_mv} mV")
        print(f"  -> OCD decoded: delay={OCD_DELAY_MS[ocd_d]} ms, threshold={ocd_mv} mV")
    finally:
        exit_factory(ser, save=False, callback_id=callback_id)


def show_f3_params(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    if not enter_factory(ser, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        return
    try:
        res = send_and_recv(
            ser, make_cmd(0xA5, 0xF3, callback_id=callback_id), timeout=1.0, callback_id=callback_id
        )
        if not res or res[1] != 0x00:
            print(f"Read 0xF3 failed: {format_status(res)}")
            return
        parsed, crc_ok = parse_param_block(res[2], F3_FIELDS, 52)
        print(f"\n========== 0xF3 System Parameters (CRC: {'OK' if crc_ok else 'MISMATCH'}) ==========")
        for key, _off, _fmt, scale, unit, desc in F3_FIELDS:
            v = parsed[key]
            v_str = f"0x{v:04X}" if scale == "hex" else f"{v} {unit}".strip()
            print(f"{key:<18} ({desc:<28}): {v_str}")
        func_cfg = parsed["func_cfg"]
        enabled_funcs = [name for bit, name in FUNC_CONFIG_BITS.items() if (func_cfg >> bit) & 1]
        ntc_cfg = parsed["ntc_cfg"]
        enabled_ntcs = [i + 1 for i in range(16) if (ntc_cfg >> i) & 1]
        print(f"  -> Enabled funcs: {', '.join(enabled_funcs) if enabled_funcs else 'None'}")
        print(f"  -> Enabled NTCs : {enabled_ntcs}")
    finally:
        exit_factory(ser, save=False, callback_id=callback_id)


def write_param_block(
    ser: serial.Serial,
    reg: int,
    fields: list,
    expected_len: int,
    updates: List[str],
    wakeup: bool = False,
    callback_id: bytes = b"",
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

    if not enter_factory(ser, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        return
    saved = False
    try:
        res = send_and_recv(
            ser, make_cmd(0xA5, reg, callback_id=callback_id), timeout=1.0, callback_id=callback_id
        )
        if not res or res[1] != 0x00 or len(res[2]) < expected_len:
            print(f"Read 0x{reg:02X} before write failed: {format_status(res)}")
            return
        buf = bytearray(res[2][: expected_len - 2])
        for k, v in parsed_updates.items():
            _, off, fmt, scale, _, _ = field_map[k]
            enc = _encode_block_value(v, fmt, scale)
            buf[off : off + len(enc)] = enc
        crc = crc16_modbus(bytes(buf))
        payload = bytes(buf) + struct.pack(">H", crc)
        wr = send_and_recv(
            ser, make_cmd(0x5A, reg, payload, callback_id=callback_id), timeout=1.0, callback_id=callback_id
        )
        print(f"Write 0x{reg:02X} -> {format_status(wr)}")
        saved = bool(wr and wr[1] == 0x00)
    finally:
        ok = exit_factory(ser, save=saved, callback_id=callback_id)
        print(f"Exit factory (save={saved}) -> {'OK' if ok else 'FAIL'}")


def show_all_status(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res03 = send_and_recv(
        ser, make_cmd(0xA5, 0x03, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id
    )
    if not res03 or res03[1] != 0x00:
        print(f"Failed to read basic info (0x03): {format_status(res03)}")
        return
    info = parse_basic_info(res03[2])

    res04 = send_and_recv(
        ser, make_cmd(0xA5, 0x04, callback_id=callback_id), timeout=1.0, callback_id=callback_id
    )
    cells = (
        [
            struct.unpack(">H", res04[2][i : i + 2])[0] / 1000.0
            for i in range(0, len(res04[2]), 2)
        ]
        if res04 and res04[1] == 0x00
        else []
    )

    res05 = send_and_recv(
        ser, make_cmd(0xA5, 0x05, callback_id=callback_id), timeout=1.0, callback_id=callback_id
    )
    hw_ver = (
        res05[2].decode("ascii", errors="replace").strip("\x00 ")
        if res05 and res05[1] == 0x00
        else "Unknown"
    )

    print("\n========== JBD BMS Basic Info (0x03/0x04/0x05) ==========")
    ver_extra = f" / {info['ver_str']}" if info["ver_str"] else ""
    print(f"Hardware  : {hw_ver}  (FW: {info['sw_ver']}{ver_extra}, Date: {info['prod_date']})")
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
        diff_mv = (max(cells) - min(cells)) * 1000
        print("Cell Volt : " + " | ".join(f"C{i+1}: {v:.3f}V" for i, v in enumerate(cells)))
        print(f"Max Delta : {diff_mv:.0f} mV")

    # 0xF6 Cell internal resistance
    res_f6 = send_and_recv(
        ser, make_cmd(0xA5, 0xF6, callback_id=callback_id), timeout=1.0, callback_id=callback_id
    )
    if res_f6 and res_f6[1] == 0x00 and res_f6[2]:
        res_vals = [
            struct.unpack(">h", res_f6[2][i : i + 2])[0] / 10.0
            for i in range(0, min(len(res_f6[2]), info["cell_count"] * 2), 2)
        ]
        print("\n========== Cell Internal Resistance (0xF6) ==========")
        print(" | ".join(f"C{i+1}: {r:.1f}mOhm" for i, r in enumerate(res_vals)))


def show_sn(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    if not enter_factory(ser, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        return
    try:
        r = send_and_recv(ser, make_cmd(0xA5, 0xA2, callback_id=callback_id), callback_id=callback_id)
        if r and r[1] == 0x00 and r[2]:
            sn_len = r[2][0]
            sn_str = r[2][1 : 1 + sn_len].decode("ascii", errors="replace")
            print(f"\nSN (0xA2) : {sn_str if sn_str else '(empty)'}")
        else:
            print(f"\nRead SN (0xA2) -> {format_status(r)}")
    finally:
        exit_factory(ser, save=False, callback_id=callback_id)


def read_all_info(ser: serial.Serial, wakeup: bool = False, callback_id: bytes = b"") -> None:
    """Read basic status, protection stats, single-register parameters, and SN."""
    show_all_status(ser, wakeup=wakeup, callback_id=callback_id)
    show_protect_stats(ser, wakeup=False, callback_id=callback_id)
    read_single_params(ser, wakeup=False, callback_id=callback_id)
    show_sn(ser, wakeup=False, callback_id=callback_id)


def main():
    parser = argparse.ArgumentParser(description="JBD BMS V19 Protocol CLI Tool")
    parser.add_argument("-p", "--port", default=DEFAULT_PORT, help=f"Serial port (default: {DEFAULT_PORT})")
    parser.add_argument("-b", "--baud", type=int, default=DEFAULT_BAUD, help=f"Baud rate (default: {DEFAULT_BAUD})")
    parser.add_argument("--wakeup", action="store_true", help="Send 4-byte 0x00 wakeup + 100ms delay before first command")
    parser.add_argument("--callback-id", type=str, help="Optional 4-byte hex callbackID (e.g. 11223344)")

    # Basic & status reads
    parser.add_argument("-a", "--read-all", action="store_true", help="Read all info (basic status, stats, params, SN)")
    parser.add_argument("--read-gprs", action="store_true", help="Read GPRS comprehensive info (0x0F)")
    parser.add_argument("--read-stats", action="store_true", help="Read protection statistics (0xAA)")
    parser.add_argument("--read-res", action="store_true", help="Read cell internal resistance (0xF6)")
    parser.add_argument("--read-mos-test", action="store_true", help="Read MOS test status (0x0C)")

    # Parameters (single-reg & 0xF2/0xF3)
    parser.add_argument("--read-params", action="store_true", help="Read protection/config parameters via single registers")
    parser.add_argument("--read-reg", type=lambda x: int(x, 0), help="Read a single register in factory mode (e.g. 0x2A)")
    parser.add_argument("--write-reg", nargs=2, metavar=("REG", "VAL"), help="Write uint16 to a single register in factory mode (e.g. 0x2A 3400)")
    parser.add_argument("--set-cap", type=float, help="Set nominal capacity in Ah (register 0x10)")
    parser.add_argument("--set-cycle-cap", type=float, help="Set cycle capacity in Ah (register 0x11)")
    parser.add_argument("--read-f2", action="store_true", help="Read 0xF2 protection parameter block")
    parser.add_argument("--read-f3", action="store_true", help="Read 0xF3 system parameter block")
    parser.add_argument("--set-f2", nargs="+", metavar="KEY=VAL", help="Update 0xF2 fields (e.g. cell_ov_prot=3650)")
    parser.add_argument("--set-f3", nargs="+", metavar="KEY=VAL", help="Update 0xF3 fields (e.g. nom_cap=110.0)")

    # SN & Custom attributes
    parser.add_argument("--read-sn", action="store_true", help="Read SN code (0xA2)")
    parser.add_argument("--write-sn", type=str, help="Write SN code (0xA2, max 31 ASCII chars)")
    parser.add_argument("--read-custom", action="store_true", help="Read 3 custom uint16 attributes (0xF0)")
    parser.add_argument("--write-custom", nargs=3, type=lambda x: int(x, 0), metavar=("V1", "V2", "V3"), help="Write 3 custom uint16 attributes (0xF0)")

    # Control & Test commands
    parser.add_argument("--mos", choices=["on", "off", "chg-off", "dsg-off"], help="Control CHG/DSG MOS (0xE1)")
    parser.add_argument("--mos-priority", choices=["user", "operator"], default="user", help="0xE1 priority: user (0x00) or operator (0xAA)")
    parser.add_argument("--test-mos", choices=["chg", "dsg"], help="Run MOS test (0x0C)")
    parser.add_argument("--force-balance", action="store_true", help="Enter force balance mode (0xF5)")
    parser.add_argument("--test-edv", type=int, metavar="MINUTES", help="Run auto EDV test with rest time in minutes (0x0D)")
    parser.add_argument("--find-car", choices=["on", "off"], help="Find vehicle buzzer control (0xF1)")
    parser.add_argument("--clear-stats", action="store_true", help="Clear protection statistics (0x0B)")
    parser.add_argument("--clear-alarm", action="store_true", help="Clear active alarms (0xE6)")
    parser.add_argument("--reset-bms", action="store_true", help="Reset/reboot BMS (0x0E)")
    parser.add_argument("--factory-reset", action="store_true", help="Restore factory default parameters (0x0A)")

    # Resistance & Timing commands
    parser.add_argument("--write-res", type=str, help="Write cell internal resistance in mOhm, comma-separated (0xF6)")
    parser.add_argument("--set-correct-time", type=int, metavar="MINUTES", help="Set static correction time in minutes (0xF7)")
    parser.add_argument("--set-report-interval", nargs=3, type=int, metavar=("STATIC_S", "CHG_S", "DSG_S"), help="Set report intervals in seconds (0xF8)")
    parser.add_argument("--set-chg-time", nargs=2, type=int, metavar=("DELAY_S", "DURATION_S"), help="Set charge time window in seconds (0xFA)")
    parser.add_argument("--set-dsg-time", nargs=2, type=int, metavar=("ENABLE_0_1", "DAYS"), help="Set discharge time limit in days (0xFB)")

    args = parser.parse_args()
    cb_id = bytes.fromhex(args.callback_id) if args.callback_id else b""
    if cb_id and len(cb_id) != 4:
        print("Error: --callback-id must be 4 bytes (8 hex chars).")
        sys.exit(1)

    with serial.Serial(args.port, args.baud, timeout=0.5) as ser:
        did_action = False
        wk = args.wakeup

        if args.set_cap is not None or args.set_cycle_cap is not None:
            did_action = True
            if not enter_factory(ser, wakeup=wk, callback_id=cb_id):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                if args.set_cap is not None:
                    raw = int(round(args.set_cap * 100))
                    r = send_and_recv(ser, make_cmd(0x5A, 0x10, struct.pack(">H", raw), cb_id), callback_id=cb_id)
                    print(f"Set nominal capacity {args.set_cap} Ah -> {format_status(r)}")
                if args.set_cycle_cap is not None:
                    raw = int(round(args.set_cycle_cap * 100))
                    r = send_and_recv(ser, make_cmd(0x5A, 0x11, struct.pack(">H", raw), cb_id), callback_id=cb_id)
                    print(f"Set cycle capacity {args.set_cycle_cap} Ah -> {format_status(r)}")
            finally:
                print("Exit factory & save ->", "OK" if exit_factory(ser, save=True, callback_id=cb_id) else "FAIL")

        if args.read_reg is not None:
            did_action = True
            if not enter_factory(ser, wakeup=wk, callback_id=cb_id):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                r = send_and_recv(ser, make_cmd(0xA5, args.read_reg, callback_id=cb_id), callback_id=cb_id)
                if r and r[1] == 0x00:
                    u16 = struct.unpack(">H", r[2][:2])[0] if len(r[2]) >= 2 else None
                    print(f"Reg 0x{args.read_reg:02X}: hex={r[2].hex()} u16={u16}")
                else:
                    print(f"Read reg 0x{args.read_reg:02X} -> {format_status(r)}")
            finally:
                exit_factory(ser, save=False, callback_id=cb_id)

        if args.write_reg is not None:
            did_action = True
            reg = int(args.write_reg[0], 0)
            val = int(args.write_reg[1], 0)
            if not enter_factory(ser, wakeup=wk, callback_id=cb_id):
                print("Failed to enter factory mode.")
                sys.exit(1)
            saved = False
            try:
                r = send_and_recv(ser, make_cmd(0x5A, reg, struct.pack(">H", val), cb_id), callback_id=cb_id)
                print(f"Write reg 0x{reg:02X} = 0x{val:04X} ({val}) -> {format_status(r)}")
                saved = bool(r and r[1] == 0x00)
            finally:
                print(f"Exit factory (save={saved}) ->", "OK" if exit_factory(ser, save=saved, callback_id=cb_id) else "FAIL")

        if args.read_all:
            did_action = True
            read_all_info(ser, wakeup=wk, callback_id=cb_id)

        if args.read_params:
            did_action = True
            read_single_params(ser, wakeup=wk, callback_id=cb_id)

        if args.read_f2:
            did_action = True
            show_f2_params(ser, wakeup=wk, callback_id=cb_id)

        if args.read_f3:
            did_action = True
            show_f3_params(ser, wakeup=wk, callback_id=cb_id)

        if args.set_f2:
            did_action = True
            write_param_block(ser, 0xF2, F2_FIELDS, 53, args.set_f2, wakeup=wk, callback_id=cb_id)

        if args.set_f3:
            did_action = True
            write_param_block(ser, 0xF3, F3_FIELDS, 52, args.set_f3, wakeup=wk, callback_id=cb_id)

        if args.read_gprs:
            did_action = True
            show_gprs_info(ser, wakeup=wk, callback_id=cb_id)

        if args.read_stats:
            did_action = True
            show_protect_stats(ser, wakeup=wk, callback_id=cb_id)

        if args.read_res:
            did_action = True
            r = send_and_recv(ser, make_cmd(0xA5, 0xF6, callback_id=cb_id), timeout=1.0, wakeup=wk, callback_id=cb_id)
            if r and r[1] == 0x00:
                vals = [struct.unpack(">h", r[2][i : i + 2])[0] / 10.0 for i in range(0, len(r[2]), 2)]
                print("Internal resistance (0xF6):", " | ".join(f"C{i+1}: {v:.1f}mOhm" for i, v in enumerate(vals)))
            else:
                print(f"Read 0xF6 -> {format_status(r)}")

        if args.write_res is not None:
            did_action = True
            vals_mohm = [float(x.strip()) for x in args.write_res.split(",") if x.strip()]
            padded = (vals_mohm + [0.0] * 30)[:30]
            payload = b"".join(struct.pack(">h", int(round(v * 10))) for v in padded)
            r = send_and_recv(ser, make_cmd(0x5A, 0xF6, payload, cb_id), timeout=1.0, wakeup=wk, callback_id=cb_id)
            print(f"Write internal resistance (0xF6) -> {format_status(r)}")

        if args.read_mos_test:
            did_action = True
            r = send_and_recv(ser, make_cmd(0xA5, 0x0C, callback_id=cb_id), wakeup=wk, callback_id=cb_id)
            if r and r[1] == 0x00 and len(r[2]) >= 2:
                dsg_s = MOS_TEST_STATES.get(r[2][0], f"Unknown({r[2][0]})")
                chg_s = MOS_TEST_STATES.get(r[2][1], f"Unknown({r[2][1]})")
                print(f"MOS Test Status (0x0C): DSG={dsg_s} | CHG={chg_s}")
            else:
                print(f"Read MOS test status (0x0C) -> {format_status(r)}")

        if args.test_mos:
            did_action = True
            code = 0x01 if args.test_mos == "chg" else 0x02
            r = send_and_recv(ser, make_cmd(0x5A, 0x0C, bytes([0x00, code]), cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Test MOS ({args.test_mos}, 0x0C) -> {format_status(r)}")

        if args.force_balance:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0xF5, b"\x00\x01", cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Force balance mode (0xF5) -> {format_status(r)}")

        if args.test_edv is not None:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0D, struct.pack(">H", args.test_edv), cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Auto EDV test ({args.test_edv} min, 0x0D) -> {format_status(r)}")

        if args.read_sn:
            did_action = True
            if not enter_factory(ser, wakeup=wk, callback_id=cb_id):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                r = send_and_recv(ser, make_cmd(0xA5, 0xA2, callback_id=cb_id), callback_id=cb_id)
                if r and r[1] == 0x00 and r[2]:
                    sn_len = r[2][0]
                    print("SN:", r[2][1 : 1 + sn_len].decode("ascii", errors="replace"))
                else:
                    print(f"Read SN (0xA2) -> {format_status(r)}")
            finally:
                exit_factory(ser, save=False, callback_id=cb_id)

        if args.write_sn is not None:
            did_action = True
            sn_bytes = args.write_sn.encode("ascii")[:31]
            if not enter_factory(ser, wakeup=wk, callback_id=cb_id):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                r = send_and_recv(ser, make_cmd(0x5A, 0xA2, bytes([len(sn_bytes)]) + sn_bytes, cb_id), callback_id=cb_id)
                print(f"Write SN (0xA2) -> {format_status(r)}")
            finally:
                exit_factory(ser, save=True, callback_id=cb_id)

        if args.read_custom:
            did_action = True
            r = send_and_recv(ser, make_cmd(0xA5, 0xF0, callback_id=cb_id), wakeup=wk, callback_id=cb_id)
            if r and r[1] == 0x00 and len(r[2]) >= 6:
                vals = struct.unpack(">HHH", r[2][:6])
                print(f"Custom attrs (0xF0): {vals[0]} (0x{vals[0]:04X}), {vals[1]} (0x{vals[1]:04X}), {vals[2]} (0x{vals[2]:04X})")
            else:
                print(f"Read custom attrs (0xF0) -> {format_status(r)}")

        if args.write_custom is not None:
            did_action = True
            payload = struct.pack(">HHH", *args.write_custom)
            r = send_and_recv(ser, make_cmd(0x5A, 0xF0, payload, cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Write custom attrs (0xF0) -> {format_status(r)}")

        if args.mos:
            did_action = True
            mos_map = {"on": 0x00, "chg-off": 0x01, "dsg-off": 0x02, "off": 0x03}
            prio = 0xAA if args.mos_priority == "operator" else 0x00
            r = send_and_recv(ser, make_cmd(0x5A, 0xE1, bytes([prio, mos_map[args.mos]]), cb_id), wakeup=wk, callback_id=cb_id)
            print(f"MOS control ({args.mos}, priority={args.mos_priority}) -> {format_status(r)}")

        if args.find_car:
            did_action = True
            val = 0x01 if args.find_car == "on" else 0x00
            r = send_and_recv(ser, make_cmd(0x5A, 0xF1, bytes([0x18, val]), cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Find car ({args.find_car}, 0xF1) -> {format_status(r)}")

        if args.clear_stats:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0B, b"\x18\x81", cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Clear protection stats (0x0B) -> {format_status(r)}")

        if args.clear_alarm:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0xE6, b"\x18\x81", cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Clear alarms (0xE6) -> {format_status(r)}")

        if args.reset_bms:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0E, b"\x81\x18", cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Reset BMS (0x0E) -> {format_status(r)}")

        if args.factory_reset:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0A, b"\x18\x81", cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Factory reset (0x0A) -> {format_status(r)}")

        if args.set_correct_time is not None:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0xF7, struct.pack(">H", args.set_correct_time), cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Set correction time ({args.set_correct_time} min, 0xF7) -> {format_status(r)}")

        if args.set_report_interval is not None:
            did_action = True
            payload = struct.pack(">HHH", *args.set_report_interval)
            r = send_and_recv(ser, make_cmd(0x5A, 0xF8, payload, cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Set report intervals {args.set_report_interval} s (0xF8) -> {format_status(r)}")

        if args.set_chg_time is not None:
            did_action = True
            payload = struct.pack(">HH", *args.set_chg_time)
            r = send_and_recv(ser, make_cmd(0x5A, 0xFA, payload, cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Set charge time window {args.set_chg_time} s (0xFA) -> {format_status(r)}")

        if args.set_dsg_time is not None:
            did_action = True
            en, days = args.set_dsg_time
            payload = struct.pack(">BH", en, days)
            r = send_and_recv(ser, make_cmd(0x5A, 0xFB, payload, cb_id), wakeup=wk, callback_id=cb_id)
            print(f"Set discharge time limit (en={en}, days={days}, 0xFB) -> {format_status(r)}")

        if not did_action:
            show_all_status(ser, wakeup=wk, callback_id=cb_id)


if __name__ == "__main__":
    main()
