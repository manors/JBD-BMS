#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import asyncio
import io
import re
import shutil
import struct
import subprocess
import sys
import time
from contextlib import contextmanager, redirect_stdout
from typing import Any, Dict, Iterator, List, Optional, Tuple

try:
    import serial
except ImportError:
    serial = None  # type: ignore

DEFAULT_ADAPTER = "hci0"
DEFAULT_APPKEY = "000000"
DEFAULT_SECOND_PASSWORD = "151683"
BLE_SVC_UUID = "0000ff00-0000-1000-8000-00805f9b34fb"
BLE_RX_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
BLE_TX_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"

DEFAULT_PORT = "/dev/ttyACM0"
DEFAULT_BAUD = 9600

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


def _extract_frame(
    buf: bytearray, cb_len: int, callback_id: bytes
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


class SerialTransport:
    """UART/RS485 serial transport using pyserial."""

    def __init__(self, port: str, baud: int = DEFAULT_BAUD):
        self.port = port
        self.baud = baud
        self.ser: Any = None

    def __enter__(self) -> "SerialTransport":
        if serial is None:
            raise RuntimeError("pyserial is required for UART mode (pip install pyserial)")
        self.ser = serial.Serial(self.port, self.baud, timeout=0.5)
        return self

    def __exit__(self, *_exc) -> None:
        if self.ser is not None:
            self.ser.close()
            self.ser = None

    def send_and_recv(
        self, cmd: bytes, timeout: float = 0.6, wakeup: bool = False, callback_id: bytes = b""
    ) -> Optional[Tuple[int, int, bytes]]:
        self.ser.reset_input_buffer()
        if wakeup:
            self.ser.write(b"\x00\x00\x00\x00")
            time.sleep(0.1)
        self.ser.write(cmd)

        cb_len = len(callback_id)
        deadline = time.time() + timeout
        buf = bytearray()
        while time.time() < deadline:
            chunk = self.ser.read(self.ser.in_waiting or 1)
            if not chunk:
                continue
            buf.extend(chunk)
            parsed = _extract_frame(buf, cb_len, callback_id)
            if parsed is not None:
                return parsed
        return None


def _get_bleak():
    try:
        from bleak import BleakClient, BleakScanner
        return BleakClient, BleakScanner
    except ImportError as exc:
        raise RuntimeError("bleak is required for BLE mode (pip install bleak)") from exc


def _is_jbd_ble_device(device: Any, adv: Any = None) -> bool:
    name = (getattr(device, "name", None) or (getattr(adv, "local_name", None) if adv else "") or "").lower()
    uuids = [u.lower() for u in (getattr(adv, "service_uuids", None) or [])] if adv else []
    return BLE_SVC_UUID in uuids or any(k in name for k in ("xiaoxiang", "jbd", "bms"))


def scan_ble_devices(adapter: str = DEFAULT_ADAPTER, duration: float = 5.0) -> List[Tuple[str, str, Optional[int]]]:
    """Scan for JBD/xiaoxiang BLE BMS devices using bleak."""
    _, BleakScanner = _get_bleak()

    async def _scan() -> List[Tuple[str, str, Optional[int]]]:
        kw = {"adapter": adapter} if sys.platform.startswith("linux") else {}
        discovered = await BleakScanner.discover(timeout=duration, return_adv=True, **kw)
        results: List[Tuple[str, str, Optional[int]]] = []
        for dev, adv in discovered.values():
            if _is_jbd_ble_device(dev, adv):
                results.append((dev.address, dev.name or adv.local_name or "", adv.rssi))
        return results

    return asyncio.run(_scan())


class BleakBleTransport:
    """Cross-platform BLE GATT transport using bleak (ff01 notify, ff02 write)."""

    def __init__(
        self,
        mac: Optional[str] = None,
        adapter: str = DEFAULT_ADAPTER,
        scan_timeout: float = 5.0,
        connect_retries: int = 10,
        appkey: str = DEFAULT_APPKEY,
        password: Optional[str] = None,
        second_password: str = DEFAULT_SECOND_PASSWORD,
        force_second_auth: bool = False,
    ):
        self.mac = mac.upper() if mac else None
        self.adapter = adapter
        self.scan_timeout = scan_timeout
        self.connect_retries = connect_retries  # 0 = infinite retries
        self.appkey = appkey
        self.password = password
        self.second_password = second_password
        self.force_second_auth = force_second_auth
        self.password_protected = False
        self.BleakClient, self.BleakScanner = _get_bleak()
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.client: Any = None
        self.selected_device: Tuple[str, str] = ("", "")
        self.rssi: Optional[int] = None
        self._buf = bytearray()
        self._event: Optional[asyncio.Event] = None
        self._pending_result: Optional[Tuple[int, int, bytes]] = None
        self._cb_len = 0
        self._callback_id = b""
        self._write_response = True
        self._ffaa_event: Optional[asyncio.Event] = None
        self._ffaa_cmd_id: Optional[int] = None
        self._ffaa_payload: Optional[bytes] = None

    @staticmethod
    def _make_ffaa(cmd_id: int, data: bytes = b"") -> bytes:
        body = bytes([cmd_id, len(data)]) + data
        return b"\xff\xaa" + body + bytes([sum(body) & 0xFF])

    @staticmethod
    def _extract_ffaa(buf: bytearray, expected_cmd: int) -> Optional[bytes]:
        while buf and buf[0] != 0xFF:
            buf.pop(0)
        while len(buf) >= 5:
            if buf[1] != 0xAA or buf[2] != expected_cmd:
                buf.pop(0)
                while buf and buf[0] != 0xFF:
                    buf.pop(0)
                continue
            pkg_len = buf[3] + 5
            if len(buf) < pkg_len:
                return None
            frame = bytes(buf[:pkg_len])
            if (sum(frame[2:-1]) & 0xFF) != frame[-1]:
                buf.pop(0)
                continue
            del buf[:pkg_len]
            return frame[4:-1]
        return None

    def _on_notify(self, _sender: Any, data: bytearray) -> None:
        self._buf.extend(data)
        if self._ffaa_event is not None and not self._ffaa_event.is_set() and self._ffaa_cmd_id is not None:
            payload = self._extract_ffaa(self._buf, self._ffaa_cmd_id)
            if payload is not None:
                self._ffaa_payload = payload
                self._ffaa_event.set()
                return
        parsed = _extract_frame(self._buf, self._cb_len, self._callback_id)
        if parsed is not None:
            self._pending_result = parsed
            if self._event is not None:
                self._event.set()

    async def _ffaa_exchange_async(
        self, client: Any, cmd_id: int, data: bytes = b"", timeout: float = 2.0
    ) -> Optional[bytes]:
        pkt = self._make_ffaa(cmd_id, data)
        self._buf.clear()
        self._ffaa_cmd_id = cmd_id
        self._ffaa_payload = None
        self._ffaa_event = asyncio.Event()
        saved_client = self.client
        self.client = client
        try:
            for i in range(0, len(pkt), 20):
                await self._write_chunk(pkt[i : i + 20])
            await asyncio.wait_for(self._ffaa_event.wait(), timeout=timeout)
            return self._ffaa_payload
        except asyncio.TimeoutError:
            return None
        finally:
            self.client = saved_client
            self._ffaa_event = None
            self._ffaa_cmd_id = None

    def _encode_mac_psw(self, rnd: int, psw: str) -> bytes:
        mac_bytes = [int(x, 16) for x in (self.mac or "00:00:00:00:00:00").split(":")]
        psw_bytes = psw.encode("ascii")[:6].ljust(6, b"\x00")
        return bytes([((m ^ p) + rnd) & 0xFF for m, p in zip(mac_bytes, psw_bytes)])
    
    async def _authenticate_async(self, client: Any) -> None:
        if self.appkey:
            payload = await self._ffaa_exchange_async(client, 0x15, self.appkey.encode("ascii"), timeout=2.0)
            if payload is None:
                print("BLE AppKey (0x15) timed out (legacy module without 0x15), continuing...", file=sys.stderr)
                return
            status = payload[-1] if payload else 0xFF
            if status == 0x02:
                self.password_protected = False
                print("BLE AppKey (0x15): no password set on module (0x02), full access granted.", file=sys.stderr)
                return
            if status != 0x00:
                raise PermissionError(f"BLE AppKey rejected by BMS (status=0x{status:02X}); override with --appkey")
            self.password_protected = True
            print("BLE AppKey (0x15): accepted (0x00), password protection active.", file=sys.stderr)
            await asyncio.sleep(0.3)

        if self.password and not self.force_second_auth:
            rr = await self._ffaa_exchange_async(client, 0x17, b"", timeout=2.0)
            if rr is None or not rr:
                raise TimeoutError("BLE getRandom (0x17) timed out")
            enc = self._encode_mac_psw(rr[0], self.password)
            payload = await self._ffaa_exchange_async(client, 0x18, enc, timeout=2.0)
            if payload is None:
                raise TimeoutError("BLE first-level password auth (0x18) timed out")
            if not payload or payload[-1] != 0x00:
                status = payload[-1] if payload else 0xFF
                raise PermissionError(f"BLE first-level password rejected by BMS (status=0x{status:02X})")
            await asyncio.sleep(0.3)
        elif self.second_password and (self.password_protected or not self.appkey):
            if self.force_second_auth:
                print("Authenticating with --second-password (0x1B) for privileged operation...", file=sys.stderr)
            else:
                print("No --password provided; authenticating with --second-password (0x1B)...", file=sys.stderr)
            rr = await self._ffaa_exchange_async(client, 0x17, b"", timeout=2.0)
            if rr is None or not rr:
                raise TimeoutError("BLE getRandom (0x17) timed out")
            enc = self._encode_mac_psw(rr[0], self.second_password)
            payload = await self._ffaa_exchange_async(client, 0x1B, enc, timeout=2.0)
            if payload is None:
                raise TimeoutError("BLE secondary password auth (0x1B) timed out")
            if not payload or payload[-1] != 0x00:
                status = payload[-1] if payload else 0xFF
                raise PermissionError(f"BLE secondary password rejected by BMS (status=0x{status:02X})")
            await asyncio.sleep(0.3)

    async def _connect_async(self) -> None:
        kw = {"adapter": self.adapter} if sys.platform.startswith("linux") else {}
        attempt = 0
        need_scan = self.mac is None
        while self.connect_retries == 0 or attempt < self.connect_retries:
            attempt += 1
            target: Any = self.mac
            try:
                if need_scan or target is None:
                    def _match(d: Any, adv: Any) -> bool:
                        ok = (d.address.upper() == self.mac) if self.mac else _is_jbd_ble_device(d, adv)
                        if ok and adv is not None:
                            self.rssi = getattr(adv, "rssi", None)
                        return ok

                    dev = await self.BleakScanner.find_device_by_filter(
                        _match, timeout=self.scan_timeout, **kw
                    )
                    if dev is None:
                        raise RuntimeError("No matching BLE BMS found during scan")
                    target = dev
                    if self.mac is None:
                        self.mac = dev.address
                        self.selected_device = (dev.address, dev.name or "")
                        print(f"Auto-connected BLE BMS: {dev.address} ({dev.name or 'Unknown'})", file=sys.stderr)
                    need_scan = False
                    await asyncio.sleep(0.5)

                client = self.BleakClient(target, timeout=12.0, **kw)
                try:
                    await client.connect()
                    await client.start_notify(BLE_RX_UUID, self._on_notify)
                    await asyncio.sleep(0.15)
                    await self._authenticate_async(client)
                    self.client = client
                    return
                except Exception:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                    raise
            except PermissionError:
                raise
            except Exception as exc:
                if "not found" in str(exc).lower() or "no matching" in str(exc).lower():
                    need_scan = True
                if self.connect_retries != 0 and attempt >= self.connect_retries:
                    raise
                delay = min(1.0 + attempt * 0.5, 5.0)
                print(f"BLE connect attempt {attempt} failed ({exc}), retrying in {delay:.1f}s...", file=sys.stderr)
                await asyncio.sleep(delay)

    async def _write_chunk(self, data: bytes) -> None:
        try:
            await self.client.write_gatt_char(BLE_TX_UUID, data, response=self._write_response)
        except Exception as exc:
            if self._write_response and "not permitted" in str(exc).lower():
                self._write_response = False
                await self.client.write_gatt_char(BLE_TX_UUID, data, response=False)
            else:
                raise

    async def _write_and_wait(
        self, cmd: bytes, timeout: float, wakeup: bool, callback_id: bytes
    ) -> Optional[Tuple[int, int, bytes]]:
        self._buf.clear()
        self._pending_result = None
        self._cb_len = len(callback_id)
        self._callback_id = callback_id
        self._event = asyncio.Event()

        if wakeup:
            await self._write_chunk(b"\x00\x00\x00\x00")
            await asyncio.sleep(0.1)

        for i in range(0, len(cmd), 20):
            await self._write_chunk(cmd[i : i + 20])

        try:
            await asyncio.wait_for(self._event.wait(), timeout=max(timeout, 1.5))
        except asyncio.TimeoutError:
            return None
        return self._pending_result

    async def _exchange_async(
        self, cmd: bytes, timeout: float, wakeup: bool, callback_id: bytes, retries: int = 3
    ) -> Optional[Tuple[int, int, bytes]]:
        for attempt in range(max(1, retries)):
            if self.client is None or not self.client.is_connected:
                await self._close_async()
                await self._connect_async()
            try:
                res = await self._write_and_wait(cmd, timeout, wakeup, callback_id)
                if res is not None:
                    return res
                if not self.client or not self.client.is_connected:
                    await self._close_async()
            except Exception:
                await self._close_async()
                if attempt == retries - 1:
                    raise
            if attempt < retries - 1:
                await asyncio.sleep(0.2)
        return None

    async def _close_async(self) -> None:
        if self.client is not None:
            try:
                await self.client.stop_notify(BLE_RX_UUID)
            except Exception:
                pass
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def __enter__(self) -> "BleakBleTransport":
        self.loop.run_until_complete(self._connect_async())
        return self

    def __exit__(self, *_exc) -> None:
        try:
            self.loop.run_until_complete(self._close_async())
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except Exception:
            pass
        finally:
            self.loop.close()

    def send_and_recv(
        self, cmd: bytes, timeout: float = 1.0, wakeup: bool = False, callback_id: bytes = b"", retries: int = 3
    ) -> Optional[Tuple[int, int, bytes]]:
        return self.loop.run_until_complete(self._exchange_async(cmd, timeout, wakeup, callback_id, retries=retries))

    def send_ffaa(self, cmd_id: int, data: bytes = b"", timeout: float = 2.0) -> Optional[bytes]:
        """Send an FF AA BLE module command and return its payload, or None on timeout."""
        async def _run() -> Optional[bytes]:
            if self.client is None or not self.client.is_connected:
                await self._close_async()
                await self._connect_async()
            return await self._ffaa_exchange_async(self.client, cmd_id, data, timeout=timeout)

        return self.loop.run_until_complete(_run())

    def get_rssi(self) -> Optional[int]:
        """Return live LE link RSSI on Linux (via btmgmt) when connected, else last scanned RSSI."""
        if sys.platform.startswith("linux") and self.mac and self.client and self.client.is_connected:
            btmgmt = shutil.which("btmgmt")
            if btmgmt:
                try:
                    out = subprocess.check_output(
                        [btmgmt, "-i", self.adapter, "conn-info", "-t", "1", self.mac],
                        stderr=subprocess.DEVNULL,
                        text=True,
                        timeout=0.8,
                    )
                    m = re.search(r"\bRSSI\s+(-?\d+)", out)
                    if m:
                        self.rssi = int(m.group(1))
                except Exception:
                    pass
        return self.rssi


def send_and_recv(
    conn: Any, cmd: bytes, timeout: float = 0.6, wakeup: bool = False, callback_id: bytes = b"", retries: int = 3
) -> Optional[Tuple[int, int, bytes]]:
    if isinstance(conn, BleakBleTransport):
        return conn.send_and_recv(cmd, timeout=timeout, wakeup=wakeup, callback_id=callback_id, retries=retries)
    return conn.send_and_recv(cmd, timeout=timeout, wakeup=wakeup, callback_id=callback_id)


def enter_factory(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> bool:
    res = send_and_recv(conn, make_cmd(0x5A, 0x00, b"\x56\x78", callback_id), wakeup=wakeup, callback_id=callback_id)
    return bool(res and res[1] == 0x00)


def exit_factory(conn: Any, save: bool = False, callback_id: bytes = b"") -> bool:
    data = b"\x28\x28" if save else b"\x00\x00"
    res = send_and_recv(conn, make_cmd(0x5A, 0x01, data, callback_id), callback_id=callback_id)
    return bool(res and res[1] == 0x00)


@contextmanager
def factory_mode(conn: Any, save_flag: Optional[List[bool]] = None, wakeup: bool = False, callback_id: bytes = b"") -> Iterator[None]:
    """Enter factory mode, yield, and exit (saving if save_flag[0] is True)."""
    if not enter_factory(conn, wakeup=wakeup, callback_id=callback_id):
        print("Failed to enter factory mode.")
        sys.exit(1)
    try:
        yield
    finally:
        save = bool(save_flag and save_flag[0])
        ok = exit_factory(conn, save=save, callback_id=callback_id)
        if save_flag is not None:
            print(f"Exit factory (save={save}) -> {'OK' if ok else 'FAIL'}")


def format_reg_value(raw_bytes: bytes, value_type: str) -> str:
    if len(raw_bytes) < 2:
        return raw_bytes.hex(" ").upper()
    u16 = struct.unpack(">H", raw_bytes[:2])[0]
    s16 = struct.unpack(">h", raw_bytes[:2])[0]
    if value_type in ("cap", "pack_v", "chg_i"):
        return f"{u16 / 100.0:.2f}"
    if value_type == "dsg_i":
        return f"{abs(s16) / 100.0:.2f}"
    if value_type == "temp":
        return f"{(u16 - 2731) / 10.0:.1f}"
    if value_type == "hex":
        return f"0x{u16:04X}"
    if value_type == "date":
        return f"{((u16 >> 9) & 0x7F) + 2000}-{(u16 >> 5) & 0x0F:02d}-{u16 & 0x1F:02d} (0x{u16:04X})"
    if value_type == "delay_pair":
        return f"{(u16 >> 8) & 0xFF}s / {u16 & 0xFF}s (0x{u16:04X})"
    return f"{u16}"


def read_single_params(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    with factory_mode(conn, wakeup=wakeup, callback_id=callback_id):
        print("\n========== JBD BMS Parameters (Single Registers) ==========")
        for reg, label, vtype in SINGLE_PARAM_REGS:
            res = send_and_recv(conn, make_cmd(0xA5, reg, callback_id=callback_id), timeout=0.4, callback_id=callback_id)
            val_str = format_reg_value(res[2], vtype) if (res and res[1] == 0x00 and res[2]) else f"[{format_status(res)}]"
            print(f"0x{reg:02X}  {label:<32}: {val_str}")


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


def parse_protect_stats(data: bytes) -> Dict[str, int]:
    return {
        name: struct.unpack(">H", data[i * 2 : i * 2 + 2])[0]
        for i, name in enumerate(PROTECT_STAT_NAMES)
        if i * 2 + 2 <= len(data)
    }


def show_protect_stats(conn: Any, wakeup: bool = False, callback_id: bytes = b"") -> None:
    res_aa = send_and_recv(conn, make_cmd(0xA5, 0xAA, callback_id=callback_id), timeout=1.0, wakeup=wakeup, callback_id=callback_id)
    if res_aa and res_aa[1] == 0x00:
        print("\n========== Protection Statistics (0xAA) ==========")
        for k, v in parse_protect_stats(res_aa[2]).items():
            print(f"{k:<28}: {v}")
    else:
        print(f"0xAA protection statistics failed: {format_status(res_aa)}")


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


def show_param_block(conn: Any, reg: int, fields: list, expected_len: int, title: str, wakeup: bool = False, callback_id: bytes = b"") -> None:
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


def write_param_block(conn: Any, reg: int, fields: list, expected_len: int, updates: List[str], wakeup: bool = False, callback_id: bytes = b"") -> None:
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
    """Continuously refresh status over a single persistent connection without flicker."""
    is_tty = sys.stdout.isatty()
    include_f6 = True
    first = True
    if is_tty:
        sys.stdout.write("\033[?25l\033[2J")
        sys.stdout.flush()
    try:
        while True:
            buf = io.StringIO()
            with redirect_stdout(buf):
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Refresh every {interval}s (Ctrl+C to stop)")
                try:
                    if use_gprs:
                        show_gprs_info(conn, wakeup=wakeup and first, callback_id=callback_id)
                    else:
                        f6_ok = show_all_status(conn, wakeup=wakeup and first, callback_id=callback_id, include_f6=include_f6)
                        if first and not f6_ok:
                            include_f6 = False
                        first = False
                except Exception as exc:
                    print(f"\nConnection/read error: {exc} (retrying...)")

            frame = buf.getvalue()
            if is_tty:
                lines = [f"{line}\033[K" for line in frame.splitlines()]
                sys.stdout.write("\033[H" + "\n".join(lines) + "\n\033[J")
            else:
                sys.stdout.write(frame)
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
    p.add_argument("--write-reg", nargs=2, metavar=("REG", "VAL"), help="Write uint16 to a single register in factory mode")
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
                        print(f"Reg 0x{args.read_reg:02X}: hex={r[2].hex()} u16={u16}")
                    else:
                        print(f"Read reg 0x{args.read_reg:02X} -> {format_status(r)}")

            if args.write_reg is not None:
                did_action = True
                reg, val = int(args.write_reg[0], 0), int(args.write_reg[1], 0)
                save_flag = [False]
                with factory_mode(conn, save_flag=save_flag, wakeup=wk, callback_id=cb_id):
                    r = send_and_recv(conn, make_cmd(0x5A, reg, struct.pack(">H", val), cb_id), callback_id=cb_id)
                    print(f"Write reg 0x{reg:02X} = 0x{val:04X} ({val}) -> {format_status(r)}")
                    save_flag[0] = bool(r and r[1] == 0x00)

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

            # Simple one-shot write commands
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


if __name__ == "__main__":
    main()
