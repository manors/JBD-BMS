# -*- coding: utf-8 -*-
"""CLI argument parsing and command dispatch for JBD BMS."""
import argparse
import struct
import sys

from .actions import (
    read_all_info,
    read_single_params,
    run_write_cmd,
    show_all_status,
    show_gprs_info,
    show_param_block,
    show_protect_stats,
    show_sn,
    watch_status,
    write_param_block,
)
from .protocol import F2_FIELDS, F3_FIELDS, MOS_TEST_STATES, format_reg_value, format_status, make_cmd
from .transport import (
    DEFAULT_ADAPTER,
    DEFAULT_APPKEY,
    DEFAULT_BAUD,
    DEFAULT_PORT,
    DEFAULT_SECOND_PASSWORD,
    BleakBleTransport,
    SerialTransport,
    factory_mode,
    scan_ble_devices,
    send_and_recv,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="JBD BMS V19 Protocol CLI Tool (Default: BLE via bleak, Fallback: UART)")
    p.add_argument("-m", "--mac", default=None, help="BLE MAC address (auto-scans first matching BMS if omitted)")
    p.add_argument("--adapter", default=DEFAULT_ADAPTER, help=f"Bluetooth adapter on Linux (default: {DEFAULT_ADAPTER})")
    p.add_argument("--appkey", type=str, default=DEFAULT_APPKEY, help=f"BLE AppKey (0x15, default: {DEFAULT_APPKEY}, '' to skip)")
    p.add_argument("--password", type=str, default=None, help="BLE first-level user password (0x18)")
    p.add_argument("--second-password", type=str, default=DEFAULT_SECOND_PASSWORD, help=f"BLE secondary password (0x1B, default: {DEFAULT_SECOND_PASSWORD}, '' to disable)")
    p.add_argument("--set-password", type=str, metavar="PW", help="Set/change 6-digit BLE first-level password (0x16)")
    p.add_argument("--clear-password", action="store_true", help="Force-clear BLE first-level password via 0x1B + 0x23")
    p.add_argument("--retries", type=int, default=10, help="BLE connect retry limit (0 = infinite; -w always retries infinitely)")
    p.add_argument("--scan", action="store_true", help="Scan for BLE JBD BMS devices and exit")
    p.add_argument("--uart", action="store_true", help="Use UART serial mode instead of BLE")
    p.add_argument("-p", "--port", default=None, help=f"UART serial port (implies --uart, default: {DEFAULT_PORT})")
    p.add_argument("-b", "--baud", type=int, default=DEFAULT_BAUD, help=f"UART baud rate (default: {DEFAULT_BAUD})")
    p.add_argument("--wakeup", action="store_true", help="Send 4-byte 0x00 wakeup + 100ms delay before first command")
    p.add_argument("--callback-id", type=str, help="Optional 4-byte hex callbackID (e.g. 11223344)")

    p.add_argument("-a", "--read-all", action="store_true", help="Read all info (basic status, stats, params, SN)")
    p.add_argument("-w", "--watch", nargs="?", const=2.0, type=float, metavar="SEC", help="Continuously monitor status over persistent connection (default: 2.0s)")
    p.add_argument("--read-gprs", action="store_true", help="Read GPRS comprehensive info (0x0F)")
    p.add_argument("--read-stats", action="store_true", help="Read protection statistics (0xAA)")
    p.add_argument("--read-res", action="store_true", help="Read cell internal resistance (0xF6)")
    p.add_argument("--read-mos-test", action="store_true", help="Read MOS test status (0x0C)")

    p.add_argument("--read-params", action="store_true", help="Read protection/config parameters via single registers")
    p.add_argument("--read-reg", type=lambda x: int(x, 0), help="Read a single register in factory mode (e.g. 0x2A)")
    p.add_argument("--write-reg", nargs=2, action="append", metavar=("REG", "VAL"), help="Write uint16 to a single register in factory mode (repeatable)")
    p.add_argument("--set-cap", type=float, help="Set nominal capacity in Ah (register 0x10)")
    p.add_argument("--set-cycle-cap", type=float, help="Set cycle capacity in Ah (register 0x11)")
    p.add_argument("--read-f2", action="store_true", help="Read 0xF2 protection parameter block")
    p.add_argument("--read-f3", action="store_true", help="Read 0xF3 system parameter block")
    p.add_argument("--set-f2", nargs="+", metavar="KEY=VAL", help="Update 0xF2 fields (e.g. cell_ov_prot=3650)")
    p.add_argument("--set-f3", nargs="+", metavar="KEY=VAL", help="Update 0xF3 fields (e.g. nom_cap=110.0)")

    p.add_argument("--read-sn", action="store_true", help="Read SN code (0xA2)")
    p.add_argument("--write-sn", type=str, help="Write SN code (0xA2, max 31 ASCII chars)")
    p.add_argument("--read-custom", action="store_true", help="Read 3 custom uint16 attributes (0xF0)")
    p.add_argument("--write-custom", nargs=3, type=lambda x: int(x, 0), metavar=("V1", "V2", "V3"), help="Write 3 custom uint16 attributes (0xF0)")

    p.add_argument("--mos", choices=["on", "off", "chg-off", "dsg-off"], help="Control CHG/DSG MOS (0xE1)")
    p.add_argument("--mos-priority", choices=["user", "operator"], default="user", help="0xE1 priority: user (0x00) or operator (0xAA)")
    p.add_argument("--test-mos", choices=["chg", "dsg"], help="Run MOS test (0x0C)")
    p.add_argument("--force-balance", action="store_true", help="Enter force balance mode (0xF5)")
    p.add_argument("--test-edv", type=int, metavar="MINUTES", help="Run auto EDV test with rest time in minutes (0x0D)")
    p.add_argument("--find-car", choices=["on", "off"], help="Find vehicle buzzer control (0xF1)")
    p.add_argument("--clear-stats", action="store_true", help="Clear protection statistics (0x0B)")
    p.add_argument("--clear-alarm", action="store_true", help="Clear active alarms (0xE6)")
    p.add_argument("--reset-bms", action="store_true", help="Reset/reboot BMS (0x0E)")
    p.add_argument("--factory-reset", action="store_true", help="Restore factory default parameters (0x0A)")

    p.add_argument("--write-res", type=str, help="Write cell internal resistance in mOhm, comma-separated (0xF6)")
    p.add_argument("--set-correct-time", type=int, metavar="MINUTES", help="Set static correction time in minutes (0xF7)")
    p.add_argument("--set-report-interval", nargs=3, type=int, metavar=("STATIC_S", "CHG_S", "DSG_S"), help="Set report intervals in seconds (0xF8)")
    p.add_argument("--set-chg-time", nargs=2, type=int, metavar=("DELAY_S", "DURATION_S"), help="Set charge time window in seconds (0xFA)")
    p.add_argument("--set-dsg-time", nargs=2, type=int, metavar=("ENABLE_0_1", "DAYS"), help="Set discharge time limit in days (0xFB)")
    return p


def main() -> None:
    args = build_parser().parse_args()
    if args.scan:
        devices = scan_ble_devices(adapter=args.adapter)
        if not devices:
            print("No JBD/xiaoxiang BLE BMS devices found.")
        else:
            for addr, name, rssi in devices:
                print(f"{addr}  {name:<24}  {f'RSSI={rssi}dBm' if rssi is not None else ''}".rstrip())
        return

    cb_id = bytes.fromhex(args.callback_id) if args.callback_id else b""
    if cb_id and len(cb_id) != 4:
        print("Error: --callback-id must be 4 bytes (8 hex chars).")
        sys.exit(1)

    connect_retries = 0 if args.watch is not None else args.retries
    if args.clear_password:
        print("Warning: Force-clearing BLE first-level password via 0x1B + 0x23 (no old password required).", file=sys.stderr)

    transport = (
        SerialTransport(args.port or DEFAULT_PORT, args.baud)
        if (args.uart or args.port is not None)
        else BleakBleTransport(
            args.mac,
            adapter=args.adapter,
            connect_retries=connect_retries,
            appkey=args.appkey,
            password=args.password,
            second_password=args.second_password,
            force_second_auth=bool(args.clear_password),
        )
    )

    try:
        with transport as conn:
            did_action = False
            wk = args.wakeup

            if args.watch is not None:
                watch_status(conn, args.watch, use_gprs=args.read_gprs, wakeup=wk, callback_id=cb_id)
                return

            if args.set_password is not None:
                did_action = True
                if not isinstance(conn, BleakBleTransport):
                    print("Error: --set-password requires BLE mode.")
                    sys.exit(1)
                if len(args.set_password) != 6:
                    print("Error: --set-password must be exactly 6 characters.")
                    sys.exit(1)
                res = conn.send_ffaa(0x16, args.set_password.encode("ascii"))
                ok = res is not None and len(res) >= 1 and res[-1] == 0x00
                print(f"Set BLE first-level password (0x16) -> {'OK' if ok else ('FAIL' if res is not None else 'NO RESPONSE')}")

            if args.clear_password:
                did_action = True
                if not isinstance(conn, BleakBleTransport):
                    print("Error: --clear-password requires BLE mode.")
                    sys.exit(1)
                res = conn.send_ffaa(0x23, b"\x01")
                ok = res is not None and (len(res) == 0 or res[-1] == 0x00)
                print(f"Clear BLE first-level password (0x23) -> {'OK' if ok else ('FAIL' if res is not None else 'NO RESPONSE')}")

            if args.set_cap is not None or args.set_cycle_cap is not None:
                did_action = True
                save_flag = [True]
                with factory_mode(conn, save_flag=save_flag, wakeup=wk, callback_id=cb_id):
                    if args.set_cap is not None:
                        r = send_and_recv(conn, make_cmd(0x5A, 0x10, struct.pack(">H", int(round(args.set_cap * 100))), cb_id), callback_id=cb_id)
                        print(f"Set nominal capacity {args.set_cap} Ah -> {format_status(r)}")
                    if args.set_cycle_cap is not None:
                        r = send_and_recv(conn, make_cmd(0x5A, 0x11, struct.pack(">H", int(round(args.set_cycle_cap * 100))), cb_id), callback_id=cb_id)
                        print(f"Set cycle capacity {args.set_cycle_cap} Ah -> {format_status(r)}")

            if args.read_reg is not None:
                did_action = True
                with factory_mode(conn, wakeup=wk, callback_id=cb_id):
                    r = send_and_recv(conn, make_cmd(0xA5, args.read_reg, callback_id=cb_id), callback_id=cb_id)
                    if r and r[1] == 0x00:
                        u16 = struct.unpack(">H", r[2][:2])[0] if len(r[2]) >= 2 else None
                        reg_fmt = {0x2D: "func_cfg", 0x2E: "ntc_cfg", 0x38: "hard_oc_sc", 0x39: "hard_delay_screl"}.get(args.read_reg)
                        extra = f"  {format_reg_value(r[2], reg_fmt)}" if reg_fmt and len(r[2]) >= 2 else ""
                        print(f"Reg 0x{args.read_reg:02X}: hex={r[2].hex()} u16={u16}{extra}")
                    else:
                        print(f"Read reg 0x{args.read_reg:02X} -> {format_status(r)}")

            if args.write_reg is not None:
                did_action = True
                save_flag = [False]
                with factory_mode(conn, save_flag=save_flag, wakeup=wk, callback_id=cb_id):
                    for reg_str, val_str in args.write_reg:
                        reg, val = int(reg_str, 0), int(val_str, 0)
                        raw = val & 0xFFFF
                        r = send_and_recv(conn, make_cmd(0x5A, reg, struct.pack(">H", raw), cb_id), callback_id=cb_id)
                        print(f"Write reg 0x{reg:02X} = 0x{raw:04X} ({val}) -> {format_status(r)}")
                        if r and r[1] == 0x00:
                            save_flag[0] = True

            if args.read_all:
                did_action = True
                read_all_info(conn, wakeup=wk, callback_id=cb_id)
            if args.read_params:
                did_action = True
                read_single_params(conn, wakeup=wk, callback_id=cb_id)
            if args.read_f2:
                did_action = True
                show_param_block(conn, 0xF2, F2_FIELDS, 53, "Protection Parameters", wakeup=wk, callback_id=cb_id)
            if args.read_f3:
                did_action = True
                show_param_block(conn, 0xF3, F3_FIELDS, 52, "System Parameters", wakeup=wk, callback_id=cb_id)
            if args.set_f2:
                did_action = True
                write_param_block(conn, 0xF2, F2_FIELDS, 53, args.set_f2, wakeup=wk, callback_id=cb_id)
            if args.set_f3:
                did_action = True
                write_param_block(conn, 0xF3, F3_FIELDS, 52, args.set_f3, wakeup=wk, callback_id=cb_id)
            if args.read_gprs:
                did_action = True
                show_gprs_info(conn, wakeup=wk, callback_id=cb_id)
            if args.read_stats:
                did_action = True
                show_protect_stats(conn, wakeup=wk, callback_id=cb_id)

            if args.read_res:
                did_action = True
                r = send_and_recv(conn, make_cmd(0xA5, 0xF6, callback_id=cb_id), timeout=1.0, wakeup=wk, callback_id=cb_id)
                if r and r[1] == 0x00:
                    vals = [struct.unpack(">h", r[2][i : i + 2])[0] / 10.0 for i in range(0, len(r[2]), 2)]
                    print("Internal resistance (0xF6):", " | ".join(f"C{i+1}: {v:.1f}mOhm" for i, v in enumerate(vals)))
                else:
                    print(f"Read 0xF6 -> {format_status(r)}")

            if args.write_res is not None:
                did_action = True
                vals_mohm = [float(x.strip()) for x in args.write_res.split(",") if x.strip()]
                payload = b"".join(struct.pack(">h", int(round(v * 10))) for v in (vals_mohm + [0.0] * 30)[:30])
                run_write_cmd(conn, 0xF6, payload, "Write internal resistance (0xF6)", wk, cb_id, timeout=1.0)

            if args.read_mos_test:
                did_action = True
                r = send_and_recv(conn, make_cmd(0xA5, 0x0C, callback_id=cb_id), wakeup=wk, callback_id=cb_id)
                if r and r[1] == 0x00 and len(r[2]) >= 2:
                    print(f"MOS Test Status (0x0C): DSG={MOS_TEST_STATES.get(r[2][0], r[2][0])} | CHG={MOS_TEST_STATES.get(r[2][1], r[2][1])}")
                else:
                    print(f"Read MOS test status (0x0C) -> {format_status(r)}")

            if args.read_sn:
                did_action = True
                show_sn(conn, wakeup=wk, callback_id=cb_id)

            if args.write_sn is not None:
                did_action = True
                sn_bytes = args.write_sn.encode("ascii")[:31]
                save_flag = [True]
                with factory_mode(conn, save_flag=save_flag, wakeup=wk, callback_id=cb_id):
                    r = send_and_recv(conn, make_cmd(0x5A, 0xA2, bytes([len(sn_bytes)]) + sn_bytes, cb_id), callback_id=cb_id)
                    print(f"Write SN (0xA2) -> {format_status(r)}")

            if args.read_custom:
                did_action = True
                r = send_and_recv(conn, make_cmd(0xA5, 0xF0, callback_id=cb_id), wakeup=wk, callback_id=cb_id)
                if r and r[1] == 0x00 and len(r[2]) >= 6:
                    v = struct.unpack(">HHH", r[2][:6])
                    print(f"Custom attrs (0xF0): {v[0]} (0x{v[0]:04X}), {v[1]} (0x{v[1]:04X}), {v[2]} (0x{v[2]:04X})")
                else:
                    print(f"Read custom attrs (0xF0) -> {format_status(r)}")

            if args.write_custom is not None:
                did_action = True
                run_write_cmd(conn, 0xF0, struct.pack(">HHH", *args.write_custom), "Write custom attrs (0xF0)", wk, cb_id)
            if args.mos:
                did_action = True
                mos_map = {"on": 0x00, "chg-off": 0x01, "dsg-off": 0x02, "off": 0x03}
                prio = 0xAA if args.mos_priority == "operator" else 0x00
                run_write_cmd(conn, 0xE1, bytes([prio, mos_map[args.mos]]), f"MOS control ({args.mos}, priority={args.mos_priority})", wk, cb_id)
            if args.test_mos:
                did_action = True
                run_write_cmd(conn, 0x0C, bytes([0x00, 0x01 if args.test_mos == "chg" else 0x02]), f"Test MOS ({args.test_mos}, 0x0C)", wk, cb_id)
            if args.force_balance:
                did_action = True
                run_write_cmd(conn, 0xF5, b"\x00\x01", "Force balance mode (0xF5)", wk, cb_id)
            if args.test_edv is not None:
                did_action = True
                run_write_cmd(conn, 0x0D, struct.pack(">H", args.test_edv), f"Auto EDV test ({args.test_edv} min, 0x0D)", wk, cb_id)
            if args.find_car:
                did_action = True
                run_write_cmd(conn, 0xF1, bytes([0x18, 0x01 if args.find_car == "on" else 0x00]), f"Find car ({args.find_car}, 0xF1)", wk, cb_id)
            if args.clear_stats:
                did_action = True
                run_write_cmd(conn, 0x0B, b"\x18\x81", "Clear protection stats (0x0B)", wk, cb_id)
            if args.clear_alarm:
                did_action = True
                run_write_cmd(conn, 0xE6, b"\x18\x81", "Clear alarms (0xE6)", wk, cb_id)
            if args.reset_bms:
                did_action = True
                run_write_cmd(conn, 0x0E, b"\x81\x18", "Reset BMS (0x0E)", wk, cb_id)
            if args.factory_reset:
                did_action = True
                run_write_cmd(conn, 0x0A, b"\x18\x81", "Factory reset (0x0A)", wk, cb_id)
            if args.set_correct_time is not None:
                did_action = True
                run_write_cmd(conn, 0xF7, struct.pack(">H", args.set_correct_time), f"Set correction time ({args.set_correct_time} min, 0xF7)", wk, cb_id)
            if args.set_report_interval is not None:
                did_action = True
                run_write_cmd(conn, 0xF8, struct.pack(">HHH", *args.set_report_interval), f"Set report intervals {args.set_report_interval} s (0xF8)", wk, cb_id)
            if args.set_chg_time is not None:
                did_action = True
                run_write_cmd(conn, 0xFA, struct.pack(">HH", *args.set_chg_time), f"Set charge time window {args.set_chg_time} s (0xFA)", wk, cb_id)
            if args.set_dsg_time is not None:
                did_action = True
                run_write_cmd(conn, 0xFB, struct.pack(">BH", *args.set_dsg_time), f"Set discharge time limit {args.set_dsg_time} (0xFB)", wk, cb_id)

            if not did_action:
                show_all_status(conn, wakeup=wk, callback_id=cb_id)
    except KeyboardInterrupt:
        print("\nStopped.")
