# -*- coding: utf-8 -*-
"""JBD BMS V19 + legacy single-register protocol definitions and frame parsers."""
import struct
from typing import Any, Dict, List, Optional, Tuple

STATUS_CODES = {
    0x00: "OK",
    0x80: "Unsupported command (0x80)",
    0x81: "Invalid operation / factory mode or precondition error (0x81)",
    0x82: "Checksum error (0x82)",
}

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

SINGLE_PARAM_REGS = [
    (0x10, "Nominal capacity (10mAh)", "cap"),
    (0x11, "Cycle capacity (10mAh)", "cap"),
    (0x12, "Cell full voltage (mV)", "mv"),
    (0x13, "Cell empty voltage (mV)", "mv"),
    (0x14, "Self-discharge rate (0.1%)", "raw"),
    (0x15, "Production date", "date"),
    (0x17, "Cycle count", "raw"),
    (0x18, "Chg OT protect (0.1K)", "temp"),
    (0x19, "Chg OT release (0.1K)", "temp"),
    (0x1A, "Chg UT protect (0.1K)", "temp"),
    (0x1B, "Chg UT release (0.1K)", "temp"),
    (0x1C, "Dsg OT protect (0.1K)", "temp"),
    (0x1D, "Dsg OT release (0.1K)", "temp"),
    (0x1E, "Dsg UT protect (0.1K)", "temp"),
    (0x1F, "Dsg UT release (0.1K)", "temp"),
    (0x20, "Pack OV protect (10mV)", "pack_v"),
    (0x21, "Pack OV release (10mV)", "pack_v"),
    (0x22, "Pack UV protect (10mV)", "pack_v"),
    (0x23, "Pack UV release (10mV)", "pack_v"),
    (0x24, "Cell OV protect (mV)", "mv"),
    (0x25, "Cell OV release (mV)", "mv"),
    (0x26, "Cell UV protect (mV)", "mv"),
    (0x27, "Cell UV release (mV)", "mv"),
    (0x28, "Chg OC protect (10mA)", "chg_i"),
    (0x29, "Dsg OC protect (10mA)", "dsg_i"),
    (0x2A, "Balance start (mV)", "mv"),
    (0x2B, "Balance delta (mV)", "mv"),
    (0x2C, "Shunt resistor (0.1mOhm)", "raw"),
    (0x2D, "Function config", "func_cfg"),
    (0x2E, "NTC config", "ntc_cfg"),
    (0x2F, "Cell count", "raw"),
    (0x30, "FET / switch time (s)", "raw"),
    (0x31, "LED work time (s)", "raw"),
    (0x32, "OCV 80% voltage (mV)", "mv"),
    (0x33, "OCV 60% voltage (mV)", "mv"),
    (0x34, "OCV 40% voltage (mV)", "mv"),
    (0x35, "OCV 20% voltage (mV)", "mv"),
    (0x36, "Hard cell OV protect (mV)", "mv"),
    (0x37, "Hard cell UV protect (mV)", "mv"),
    (0x38, "Hard SC / DSG OC2 cfg", "hard_oc_sc"),
    (0x39, "Hard UV/OV dly / SC rel", "hard_delay_screl"),
    (0x3A, "Chg UT/OT delay (s)", "delay_pair"),
    (0x3B, "Dsg UT/OT delay (s)", "delay_pair"),
    (0x3C, "Pack UV/OV delay (s)", "delay_pair"),
    (0x3D, "Cell UV/OV delay (s)", "delay_pair"),
    (0x3E, "Chg OC delay/rel (s)", "delay_pair"),
    (0x3F, "Dsg OC delay/rel (s)", "delay_pair"),
    (0x42, "OCV 90% voltage (mV)", "mv"),
    (0x43, "OCV 70% voltage (mV)", "mv"),
    (0x44, "OCV 50% voltage (mV)", "mv"),
    (0x45, "OCV 30% voltage (mV)", "mv"),
    (0x46, "OCV 10% voltage (mV)", "mv"),
]

FUNCTION_CONFIG_FLAGS = {
    0: "SW_EN",
    1: "LOAD_EN",
    2: "BAL_EN",
    3: "CHG_BAL",
    4: "LED_EN",
    5: "LED_NUM",
    6: "FCC_LIMIT",
    7: "RTC_EN",
    8: "CHG_HANDSHAKE",
    9: "GPS_EN",
    10: "BUZZER_EN",
}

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

HCUVP_DELAY_S = {0: 1, 1: 4, 2: 8, 3: 16}
HCOVP_DELAY_S = {0: 1, 1: 2, 2: 4, 3: 8}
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
    """Modbus CRC-16 (poly 0xA001, init 0xFFFF) per V19 section 7.11."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if (crc & 0x0001) else (crc >> 1)
    return crc & 0xFFFF


def format_status(res: Optional[Tuple[int, int, bytes]]) -> str:
    if res is None:
        return "NO RESPONSE (timeout)"
    return STATUS_CODES.get(res[1], f"ERR 0x{res[1]:02X}")


def make_cmd(rw: int, reg: int, data: bytes = b"", callback_id: bytes = b"") -> bytes:
    """Build a JBD frame. rw: 0xA5=read, 0x5A=write. Optional 4-byte callback_id."""
    if callback_id and len(callback_id) != 4:
        raise ValueError("callback_id must be exactly 4 bytes")
    body = bytes([reg, len(data)]) + data
    chk = (0x10000 - sum(body)) & 0xFFFF
    return bytes([0xDD, rw]) + body + struct.pack(">H", chk) + bytes([0x77]) + callback_id


def extract_frame(
    buf: bytearray, cb_len: int = 0, callback_id: bytes = b""
) -> Optional[Tuple[int, int, bytes]]:
    """Extract and validate one JBD frame from buf, or return None if incomplete."""
    while buf and buf[0] != 0xDD:
        buf.pop(0)

    while len(buf) >= 4:
        data_len = buf[3]
        frame_len = 4 + data_len + 2 + 1 + cb_len
        if len(buf) < frame_len:
            return None

        frame = bytes(buf[:frame_len])
        stop_idx = 4 + data_len + 2
        chk_recv = struct.unpack(">H", frame[4 + data_len : 4 + data_len + 2])[0]
        chk_calc = (0x10000 - sum(frame[2 : 4 + data_len])) & 0xFFFF
        valid = (
            frame[stop_idx] == 0x77
            and chk_recv == chk_calc
            and (not cb_len or frame[stop_idx + 1 :] == callback_id)
        )
        if not valid:
            buf.pop(0)
            while buf and buf[0] != 0xDD:
                buf.pop(0)
            continue

        del buf[:frame_len]
        return frame[1], frame[2], frame[4 : 4 + data_len]
    return None


def format_reg_value(raw_bytes: bytes, value_type: str) -> str:
    if len(raw_bytes) < 2:
        return raw_bytes.hex(" ").upper()
    u16 = struct.unpack(">H", raw_bytes[:2])[0]
    s16 = struct.unpack(">h", raw_bytes[:2])[0]
    if value_type == "cap":
        return f"{u16} ({u16 / 100.0:.2f} Ah)"
    if value_type == "pack_v":
        return f"{u16} ({u16 / 100.0:.2f} V)"
    if value_type == "chg_i":
        return f"{u16} ({u16 / 100.0:.2f} A)"
    if value_type == "dsg_i":
        return f"{s16} ({abs(s16) / 100.0:.2f} A)"
    if value_type == "temp":
        return f"{u16} ({(u16 - 2731) / 10.0:.1f} C)"
    if value_type == "hex":
        return f"0x{u16:04X}"
    if value_type == "func_cfg":
        flags = [name for bit, name in FUNCTION_CONFIG_FLAGS.items() if (u16 >> bit) & 1]
        flags.extend(f"bit{bit}" for bit in range(11, 16) if (u16 >> bit) & 1)
        return f"0x{u16:04X} ({', '.join(flags) if flags else 'None'})"
    if value_type == "ntc_cfg":
        ntcs = [f"NTC{bit + 1}" for bit in range(16) if (u16 >> bit) & 1]
        return f"0x{u16:04X} ({', '.join(ntcs) if ntcs else 'None'})"
    if value_type == "hard_oc_sc":
        hi, lo = (u16 >> 8) & 0xFF, u16 & 0xFF
        rsns = (hi >> 7) & 1
        sc_dly = SCD_DELAY_US.get((hi >> 3) & 0x03, (hi >> 3) & 0x03)
        sc_mv = (SCD_THRESH_MV_RSNS1 if rsns else SCD_THRESH_MV_RSNS0).get(hi & 0x07, hi & 0x07)
        oc_dly = OCD_DELAY_MS.get((lo >> 4) & 0x07, (lo >> 4) & 0x07)
        oc_mv = (OCD_THRESH_MV_RSNS1 if rsns else OCD_THRESH_MV_RSNS0).get(lo & 0x0F, lo & 0x0F)
        return f"0x{u16:04X} (RSNS={rsns}, SC={sc_mv}mV/{sc_dly}us, OCD2={oc_mv}mV/{oc_dly}ms)"
    if value_type == "hard_delay_screl":
        hi, lo = (u16 >> 8) & 0xFF, u16 & 0xFF
        uv_dly = HCUVP_DELAY_S.get((hi >> 6) & 0x03, (hi >> 6) & 0x03)
        ov_dly = HCOVP_DELAY_S.get((hi >> 4) & 0x03, (hi >> 4) & 0x03)
        return f"0x{u16:04X} (HUV_dly={uv_dly}s, HOV_dly={ov_dly}s, SC_rel={lo}s)"
    if value_type == "date":
        return f"0x{u16:04X} ({((u16 >> 9) & 0x7F) + 2000}-{(u16 >> 5) & 0x0F:02d}-{u16 & 0x1F:02d})"
    if value_type == "delay_pair":
        return f"0x{u16:04X} ({(u16 >> 8) & 0xFF}s / {u16 & 0xFF}s)"
    return f"{u16}"


def parse_basic_info(data: bytes) -> Dict[str, Any]:
    total_v = struct.unpack(">H", data[0:2])[0] / 100.0
    current = struct.unpack(">h", data[2:4])[0] / 100.0
    rem_cap = struct.unpack(">H", data[4:6])[0] / 100.0
    nom_cap = struct.unpack(">H", data[6:8])[0] / 100.0
    cycles = struct.unpack(">H", data[8:10])[0]

    prod_raw = struct.unpack(">H", data[10:12])[0]
    bal_mask = (struct.unpack(">H", data[14:16])[0] << 16) | struct.unpack(">H", data[12:14])[0]
    prot_raw = struct.unpack(">H", data[16:18])[0]
    sw_ver = f"V{data[18] >> 4}.{data[18] & 0x0F}"
    rsoc, mos_raw, cell_count, ntc_count = data[19], data[20], data[21], data[22]

    temps: List[float] = []
    offset = 23
    for _ in range(ntc_count):
        if offset + 2 <= len(data):
            temps.append(round((struct.unpack(">H", data[offset : offset + 2])[0] - 2731) / 10.0, 1))
            offset += 2

    humidity = data[offset] if offset < len(data) else None
    offset += 1
    ver_str = data[offset : offset + 13].decode("ascii", errors="ignore").strip("\x00 ") if offset + 13 <= len(data) else ""

    return {
        "total_v": total_v,
        "current": current,
        "power_w": round(total_v * current, 2),
        "rem_cap": rem_cap,
        "nom_cap": nom_cap,
        "rsoc": rsoc,
        "cycles": cycles,
        "prod_date": f"{((prod_raw >> 9) & 0x7F) + 2000}-{(prod_raw >> 5) & 0x0F:02d}-{prod_raw & 0x1F:02d}",
        "balancing": [i + 1 for i in range(32) if (bal_mask >> i) & 1],
        "protection": [name for bit, name in PROTECTION_FLAGS.items() if (prot_raw >> bit) & 1],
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
    prot_raw = struct.unpack(">H", data[10:12])[0]
    bal_mask = (struct.unpack(">H", data[18:20])[0] << 16) | struct.unpack(">H", data[16:18])[0]
    mos_raw, ntc_count = data[22], data[23]

    offset = 24
    temps: List[float] = []
    for _ in range(ntc_count):
        if offset + 2 <= len(data):
            temps.append(round((struct.unpack(">H", data[offset : offset + 2])[0] - 2731) / 10.0, 1))
            offset += 2

    cell_count = data[offset] if offset < len(data) else 0
    offset += 1
    cells: List[float] = []
    for _ in range(cell_count):
        if offset + 2 <= len(data):
            cells.append(struct.unpack(">H", data[offset : offset + 2])[0] / 1000.0)
            offset += 2

    cur_code = data[offset] if offset < len(data) else None
    offset += 1
    recent_chg = struct.unpack(">H", data[offset : offset + 2])[0] / 100.0 if offset + 2 <= len(data) else None
    offset += 2
    runtime_min = struct.unpack(">H", data[offset : offset + 2])[0] if offset + 2 <= len(data) else None
    offset += 2
    seq_no = struct.unpack(">H", data[offset : offset + 2])[0] if offset + 2 <= len(data) else None
    offset += 2
    humidity = data[offset] if offset < len(data) else None

    return {
        "status_flags": [name for bit, name in GPRS_STATUS_FLAGS.items() if (status_byte >> bit) & 1],
        "total_v": struct.unpack(">H", data[1:3])[0] / 100.0,
        "current": struct.unpack(">h", data[3:5])[0] / 100.0,
        "rsoc": data[5],
        "rem_cap": struct.unpack(">H", data[6:8])[0] / 100.0,
        "full_cap": struct.unpack(">H", data[8:10])[0] / 100.0,
        "protection": [name for bit, name in PROTECTION_FLAGS.items() if (prot_raw >> bit) & 1],
        "max_cell": struct.unpack(">H", data[12:14])[0] / 1000.0,
        "min_cell": struct.unpack(">H", data[14:16])[0] / 1000.0,
        "balancing": [i + 1 for i in range(32) if (bal_mask >> i) & 1],
        "cycles": struct.unpack(">H", data[20:22])[0],
        "chg_mos": bool(mos_raw & 0x01),
        "dsg_mos": bool(mos_raw & 0x02),
        "temps": temps,
        "cells": cells,
        "cur_state": GPRS_CURRENT_STATES.get(cur_code, f"Code {cur_code}") if cur_code is not None else None,
        "recent_chg_cap": recent_chg,
        "runtime_min": runtime_min,
        "seq_no": seq_no,
        "humidity": humidity,
    }


def parse_protect_stats(data: bytes) -> Dict[str, int]:
    return {
        name: struct.unpack(">H", data[i * 2 : i * 2 + 2])[0]
        for i, name in enumerate(PROTECT_STAT_NAMES)
        if i * 2 + 2 <= len(data)
    }


def parse_param_block(data: bytes, fields: list, expected_len: int) -> Tuple[Dict[str, Any], bool]:
    if len(data) < expected_len:
        raise ValueError(f"Expected {expected_len} bytes, got {len(data)}")
    crc_ok = struct.unpack(">H", data[expected_len - 2 : expected_len])[0] == crc16_modbus(data[: expected_len - 2])
    parsed: Dict[str, Any] = {}
    for key, off, fmt, scale, _unit, _desc in fields:
        val = struct.unpack(fmt, data[off : off + struct.calcsize(fmt)])[0]
        if scale == "temp":
            parsed[key] = round((val - 2731) / 10.0, 1)
        elif scale in ("hex", 1):
            parsed[key] = val
        else:
            parsed[key] = round(val * scale, 4)
    return parsed, crc_ok
