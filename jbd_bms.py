#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import struct
import sys
import time
from typing import Dict, List, Optional, Tuple

import serial

DEFAULT_PORT = "/dev/ttyACM0"
DEFAULT_BAUD = 9600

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

# 0x0F Auto-report status flags
REPORT_STATUS_FLAGS = {
    0: "Low capacity alarm (5%/10%)",
    1: "Normal protection report",
    2: "NTC disconnected or shorted",
    3: "Balance wire disconnected",
    4: "Severe overcharge",
    5: "Severe over-discharge",
    6: "Invalid parameter state",
    7: "MOS damaged",
}


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def make_cmd(rw: int, reg: int, data: bytes = b"") -> bytes:
    """rw: 0xA5=read, 0x5A=write"""
    body = bytes([reg, len(data)]) + data
    chk = (0x10000 - sum(body)) & 0xFFFF
    return bytes([0xDD, rw]) + body + struct.pack(">H", chk) + bytes([0x77])


def send_and_recv(
    ser: serial.Serial, cmd: bytes, timeout: float = 1.0
) -> Optional[Tuple[int, int, bytes]]:
    """Returns (cmd_id, status, payload) or None on timeout."""
    ser.reset_input_buffer()
    ser.write(cmd)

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
            frame_len = 4 + data_len + 2 + 1
            if len(buf) >= frame_len:
                frame = bytes(buf[:frame_len])
                if frame[-1] != 0x77:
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
                return cmd_id, status, payload
    return None


def enter_factory(ser: serial.Serial) -> bool:
    res = send_and_recv(ser, make_cmd(0x5A, 0x00, b"\x56\x78"))
    return bool(res and res[1] == 0x00)


def exit_factory(ser: serial.Serial, save: bool = False) -> bool:
    data = b"\x28\x28" if save else b"\x00\x00"
    res = send_and_recv(ser, make_cmd(0x5A, 0x01, data))
    return bool(res and res[1] == 0x00)


def parse_basic_info(data: bytes) -> Dict:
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


def parse_protect_stats(data: bytes) -> Dict[str, int]:
    stats: Dict[str, int] = {}
    for i, name in enumerate(PROTECT_STAT_NAMES):
        off = i * 2
        if off + 2 <= len(data):
            stats[name] = struct.unpack(">H", data[off : off + 2])[0]
    return stats


def parse_f2_params(data: bytes) -> Dict:
    if len(data) < 51:
        return {}
    return {
        "Cell OV protect (mV)": struct.unpack(">H", data[0:2])[0],
        "Cell OV release (mV)": struct.unpack(">H", data[2:4])[0],
        "Cell UV protect (mV)": struct.unpack(">H", data[4:6])[0],
        "Cell UV release (mV)": struct.unpack(">H", data[6:8])[0],
        "Pack OV protect (V)": struct.unpack(">H", data[8:10])[0] / 100.0,
        "Pack OV release (V)": struct.unpack(">H", data[10:12])[0] / 100.0,
        "Pack UV protect (V)": struct.unpack(">H", data[12:14])[0] / 100.0,
        "Pack UV release (V)": struct.unpack(">H", data[14:16])[0] / 100.0,
        "Chg OT protect (C)": round((struct.unpack(">H", data[20:22])[0] - 2731) / 10.0, 1),
        "Chg UT protect (C)": round((struct.unpack(">H", data[24:26])[0] - 2731) / 10.0, 1),
        "Dsg OT protect (C)": round((struct.unpack(">H", data[28:30])[0] - 2731) / 10.0, 1),
        "Dsg UT protect (C)": round((struct.unpack(">H", data[32:34])[0] - 2731) / 10.0, 1),
        "Chg OC protect (A)": struct.unpack(">H", data[40:42])[0] / 100.0,
        "Dsg OC protect (A)": abs(struct.unpack(">h", data[44:46])[0]) / 100.0,
    }


def parse_f3_params(data: bytes) -> Dict:
    if len(data) < 50:
        return {}
    return {
        "Function config": f"0x{struct.unpack('>H', data[0:2])[0]:04X}",
        "NTC config": f"0x{struct.unpack('>H', data[2:4])[0]:04X}",
        "Cell count": struct.unpack(">H", data[4:6])[0],
        "Shunt resistor (mOhm)": struct.unpack(">H", data[6:8])[0] / 10.0,
        "Balance start (mV)": struct.unpack(">H", data[8:10])[0],
        "Balance delta (mV)": struct.unpack(">H", data[10:12])[0],
        "Nominal capacity (Ah)": struct.unpack(">H", data[20:22])[0] / 100.0,
        "Cycle capacity (Ah)": struct.unpack(">H", data[22:24])[0] / 100.0,
        "Cell full voltage (mV)": struct.unpack(">H", data[24:26])[0],
        "Cell empty voltage (mV)": struct.unpack(">H", data[26:28])[0],
        "Self-discharge rate (%)": struct.unpack(">H", data[28:30])[0] / 10.0,
    }


def show_all_status(ser: serial.Serial) -> None:
    res03 = send_and_recv(ser, make_cmd(0xA5, 0x03))
    if not res03 or res03[1] != 0x00:
        print("Failed to read basic info (0x03) or timed out.")
        return
    info = parse_basic_info(res03[2])

    res04 = send_and_recv(ser, make_cmd(0xA5, 0x04))
    cells = (
        [
            struct.unpack(">H", res04[2][i : i + 2])[0] / 1000.0
            for i in range(0, len(res04[2]), 2)
        ]
        if res04 and res04[1] == 0x00
        else []
    )

    res05 = send_and_recv(ser, make_cmd(0xA5, 0x05))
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

    # 0xAA Protection statistics
    res_aa = send_and_recv(ser, make_cmd(0xA5, 0xAA))
    if res_aa and res_aa[1] == 0x00:
        stats = parse_protect_stats(res_aa[2])
        print("\n========== Protection Statistics (0xAA) ==========")
        for k, v in stats.items():
            print(f"{k:<28}: {v}")
    else:
        print("\n[Info] 0xAA protection statistics timed out or not supported.")

    # 0xF6 Cell internal resistance
    res_f6 = send_and_recv(ser, make_cmd(0xA5, 0xF6))
    if res_f6 and res_f6[1] == 0x00 and res_f6[2]:
        res_vals = [
            struct.unpack(">h", res_f6[2][i : i + 2])[0] / 10.0
            for i in range(0, min(len(res_f6[2]), info["cell_count"] * 2), 2)
        ]
        print("\n========== Cell Internal Resistance (0xF6) ==========")
        print(" | ".join(f"C{i+1}: {r:.1f}mOhm" for i, r in enumerate(res_vals)))


def main():
    parser = argparse.ArgumentParser(description="JBD BMS V19 Protocol CLI Tool")
    parser.add_argument("-p", "--port", default=DEFAULT_PORT, help=f"Serial port (default: {DEFAULT_PORT})")
    parser.add_argument("-b", "--baud", type=int, default=DEFAULT_BAUD, help=f"Baud rate (default: {DEFAULT_BAUD})")

    # Capacity settings
    parser.add_argument("--set-cap", type=float, help="Set nominal capacity in Ah (register 0x10)")
    parser.add_argument("--set-cycle-cap", type=float, help="Set cycle capacity in Ah (register 0x11)")

    # Other commands
    parser.add_argument("--read-params", action="store_true", help="Read F2/F3 protection and config parameters")
    parser.add_argument("--read-sn", action="store_true", help="Read SN code (0xA2)")
    parser.add_argument("--write-sn", type=str, help="Write SN code (0xA2, max 31 ASCII chars)")
    parser.add_argument("--mos", choices=["on", "off", "chg-off", "dsg-off"], help="Control CHG/DSG MOS (0xE1)")
    parser.add_argument("--clear-stats", action="store_true", help="Clear protection statistics (0x0B)")
    parser.add_argument("--clear-alarm", action="store_true", help="Clear active alarms (0xE6)")
    parser.add_argument("--reset-bms", action="store_true", help="Reset/reboot BMS (0x0E)")

    args = parser.parse_args()

    with serial.Serial(args.port, args.baud, timeout=0.5) as ser:
        did_action = False

        if args.set_cap is not None or args.set_cycle_cap is not None:
            did_action = True
            if not enter_factory(ser):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                if args.set_cap is not None:
                    raw = int(round(args.set_cap * 100))
                    r = send_and_recv(ser, make_cmd(0x5A, 0x10, struct.pack(">H", raw)))
                    print(f"Set nominal capacity {args.set_cap} Ah -> {'OK' if r and r[1] == 0 else 'FAIL'}")
                if args.set_cycle_cap is not None:
                    raw = int(round(args.set_cycle_cap * 100))
                    r = send_and_recv(ser, make_cmd(0x5A, 0x11, struct.pack(">H", raw)))
                    print(f"Set cycle capacity {args.set_cycle_cap} Ah -> {'OK' if r and r[1] == 0 else 'FAIL'}")
            finally:
                print("Exit factory & save ->", "OK" if exit_factory(ser, save=True) else "FAIL")

        if args.read_params:
            did_action = True
            if not enter_factory(ser):
                print("Failed to enter factory mode.")
                sys.exit(1)
            try:
                r2 = send_and_recv(ser, make_cmd(0xA5, 0xF2))
                if r2 and r2[1] == 0x00:
                    print("\n========== F2 Protection Parameters ==========")
                    for k, v in parse_f2_params(r2[2]).items():
                        print(f"{k:<24}: {v}")
                r3 = send_and_recv(ser, make_cmd(0xA5, 0xF3))
                if r3 and r3[1] == 0x00:
                    print("\n========== F3 Function & Capacity Parameters ==========")
                    for k, v in parse_f3_params(r3[2]).items():
                        print(f"{k:<24}: {v}")
            finally:
                exit_factory(ser, save=False)

        if args.read_sn:
            did_action = True
            if enter_factory(ser):
                try:
                    r = send_and_recv(ser, make_cmd(0xA5, 0xA2))
                    if r and r[1] == 0x00 and r[2]:
                        sn_len = r[2][0]
                        print("SN:", r[2][1 : 1 + sn_len].decode("ascii", errors="replace"))
                    else:
                        print("Failed to read SN.")
                finally:
                    exit_factory(ser, save=False)

        if args.write_sn is not None:
            did_action = True
            sn_bytes = args.write_sn.encode("ascii")[:31]
            if enter_factory(ser):
                try:
                    r = send_and_recv(ser, make_cmd(0x5A, 0xA2, bytes([len(sn_bytes)]) + sn_bytes))
                    print("Write SN ->", "OK" if r and r[1] == 0 else "FAIL")
                finally:
                    exit_factory(ser, save=True)

        if args.mos:
            did_action = True
            mos_map = {"on": 0x00, "chg-off": 0x01, "dsg-off": 0x02, "off": 0x03}
            r = send_and_recv(ser, make_cmd(0x5A, 0xE1, bytes([0x00, mos_map[args.mos]])))
            print(f"MOS control ({args.mos}) ->", "OK" if r and r[1] == 0 else "FAIL")

        if args.clear_stats:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0B, b"\x18\x81"))
            print("Clear protection stats (0x0B) ->", "OK" if r and r[1] == 0 else "FAIL")

        if args.clear_alarm:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0xE6, b"\x18\x81"))
            print("Clear alarms (0xE6) ->", "OK" if r and r[1] == 0 else "FAIL")

        if args.reset_bms:
            did_action = True
            r = send_and_recv(ser, make_cmd(0x5A, 0x0E, b"\x81\x18"))
            print("Reset BMS (0x0E) ->", "OK" if r and r[1] == 0 else "FAIL")

        if not did_action:
            show_all_status(ser)


if __name__ == "__main__":
    main()