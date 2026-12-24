# -*- coding: utf-8 -*-
"""Serial (UART) and BLE (bleak) transports, plus factory-mode session helpers."""
import asyncio
from contextlib import contextmanager
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Iterator, List, Optional, Tuple

from .protocol import extract_frame, make_cmd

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
            parsed = extract_frame(buf, cb_len, callback_id)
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
        parsed = extract_frame(self._buf, self._cb_len, self._callback_id)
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
def factory_mode(
    conn: Any, save_flag: Optional[List[bool]] = None, wakeup: bool = False, callback_id: bytes = b""
) -> Iterator[None]:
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
