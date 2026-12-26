"""Async BLE client for JBD BMS via Home Assistant Bluetooth / ESPHome Bluetooth Proxy."""
from __future__ import annotations

import asyncio
import logging
import struct
from typing import Any

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .const import BLE_RX_UUID, BLE_TX_UUID
from .protocol import (
    extract_frame,
    make_cmd,
    parse_basic_info,
    parse_protect_stats,
)

_LOGGER = logging.getLogger(__name__)


class JbdBleError(Exception):
    """Base exception for JBD BMS BLE errors."""


class JbdBleConnectionError(JbdBleError):
    """Raised when BLE connection or communication fails."""


class JbdBleAuthError(JbdBleError):
    """Raised when BLE AppKey or password is rejected."""


class JbdBmsBleClient:
    """Thread/task-safe BLE GATT client for JBD BMS."""

    def __init__(
        self,
        hass: HomeAssistant,
        mac: str,
        appkey: str = "000000",
        password: str = "",
        persistent: bool = False,
    ) -> None:
        self.hass = hass
        self.mac = mac.upper()
        self.appkey = appkey
        self.password = password
        self.persistent = persistent

        self._lock = asyncio.Lock()
        self._client: BleakClientWithServiceCache | None = None
        self._buf = bytearray()
        self._event: asyncio.Event | None = None
        self._pending_result: tuple[int, int, bytes] | None = None
        self._ffaa_event: asyncio.Event | None = None
        self._ffaa_cmd_id: int | None = None
        self._ffaa_payload: bytes | None = None
        self._write_response = True

    def _on_disconnect(self, _client: BleakClientWithServiceCache) -> None:
        _LOGGER.debug("BLE disconnected from %s", self.mac)
        self._client = None

    @staticmethod
    def _make_ffaa(cmd_id: int, data: bytes = b"") -> bytes:
        body = bytes([cmd_id, len(data)]) + data
        return b"\xff\xaa" + body + bytes([sum(body) & 0xFF])

    @staticmethod
    def _extract_ffaa(buf: bytearray, expected_cmd: int) -> bytes | None:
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
        parsed = extract_frame(self._buf, 0, b"")
        if parsed is not None:
            self._pending_result = parsed
            if self._event is not None:
                self._event.set()

    async def _write_chunk(self, client: BleakClientWithServiceCache, data: bytes) -> None:
        try:
            await client.write_gatt_char(BLE_TX_UUID, data, response=self._write_response)
        except Exception as exc:
            if self._write_response and "not permitted" in str(exc).lower():
                self._write_response = False
                await client.write_gatt_char(BLE_TX_UUID, data, response=False)
            else:
                raise

    async def _ffaa_exchange(
        self, client: BleakClientWithServiceCache, cmd_id: int, data: bytes = b"", timeout: float = 3.5
    ) -> bytes | None:
        pkt = self._make_ffaa(cmd_id, data)
        self._buf.clear()
        self._ffaa_cmd_id = cmd_id
        self._ffaa_payload = None
        self._ffaa_event = asyncio.Event()
        try:
            for i in range(0, len(pkt), 20):
                await self._write_chunk(client, pkt[i : i + 20])
            await asyncio.wait_for(self._ffaa_event.wait(), timeout=timeout)
            return self._ffaa_payload
        except asyncio.TimeoutError:
            return None
        finally:
            self._ffaa_event = None
            self._ffaa_cmd_id = None

    def _encode_mac_psw(self, rnd: int, psw: str) -> bytes:
        mac_bytes = [int(x, 16) for x in self.mac.split(":")]
        psw_bytes = psw.encode("ascii")[:6].ljust(6, b"\x00")
        return bytes([((m ^ p) + rnd) & 0xFF for m, p in zip(mac_bytes, psw_bytes)])

    async def _authenticate(self, client: BleakClientWithServiceCache) -> None:
        password_active = False
        if self.appkey:
            payload = await self._ffaa_exchange(client, 0x15, self.appkey.encode("ascii"), timeout=3.5)
            if payload is None:
                _LOGGER.debug("BLE AppKey (0x15) timed out on %s (legacy module), continuing", self.mac)
                return
            status = payload[-1] if payload else 0xFF
            if status == 0x02:
                _LOGGER.debug("BLE AppKey (0x15) on %s: no password set (0x02)", self.mac)
                return
            if status != 0x00:
                raise JbdBleAuthError(f"BLE AppKey rejected (status=0x{status:02X})")
            password_active = True
            await asyncio.sleep(0.2)

        if self.password and (password_active or not self.appkey):
            for attempt in range(2):
                rr = await self._ffaa_exchange(client, 0x17, b"", timeout=3.5)
                if not rr:
                    raise JbdBleConnectionError("BLE getRandom (0x17) timed out")
                enc = self._encode_mac_psw(rr[0], self.password)
                payload = await self._ffaa_exchange(client, 0x18, enc, timeout=3.5)
                if payload is None:
                    raise JbdBleConnectionError("BLE password auth (0x18) timed out")
                if payload and payload[-1] == 0x00:
                    await asyncio.sleep(0.2)
                    break
                status = payload[-1] if payload else 0xFF
                if attempt == 0:
                    _LOGGER.debug("BLE password auth (0x18) returned 0x%02X on %s, retrying once", status, self.mac)
                    await asyncio.sleep(0.2)
                    continue
                raise JbdBleAuthError(f"BLE password rejected (status=0x{status:02X})")

    async def _ensure_connected(self) -> BleakClientWithServiceCache:
        if self._client is not None and self._client.is_connected:
            return self._client

        await self._close_unlocked()
        ble_device = bluetooth.async_ble_device_from_address(self.hass, self.mac, connectable=True)
        if ble_device is None:
            raise JbdBleConnectionError(
                f"BLE device {self.mac} not found in Home Assistant Bluetooth cache / proxy"
            )

        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            f"JBD BMS ({self.mac})",
            disconnected_callback=self._on_disconnect,
            max_attempts=6,
            ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                self.hass, self.mac, connectable=True
            ),
            use_services_cache=True,
        )
        try:
            await client.start_notify(BLE_RX_UUID, self._on_notify)
            await asyncio.sleep(0.15)
            await self._authenticate(client)
        except Exception:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        self._client = client
        return client

    async def _close_unlocked(self) -> None:
        if self._client is not None:
            client = self._client
            self._client = None
            try:
                await client.disconnect()
            except Exception:
                pass

    async def async_disconnect(self) -> None:
        async with self._lock:
            await self._close_unlocked()

    async def _send_and_recv(
        self, client: BleakClientWithServiceCache, cmd: bytes, timeout: float = 3.5, retries: int = 3
    ) -> tuple[int, int, bytes] | None:
        for attempt in range(retries):
            self._buf.clear()
            self._pending_result = None
            self._event = asyncio.Event()
            try:
                for i in range(0, len(cmd), 20):
                    await self._write_chunk(client, cmd[i : i + 20])
                await asyncio.wait_for(self._event.wait(), timeout=timeout)
                if self._pending_result is not None:
                    return self._pending_result
            except asyncio.TimeoutError:
                pass
            finally:
                self._event = None
            if attempt < retries - 1:
                await asyncio.sleep(0.15)
        return None

    async def _read_sn_unlocked(self, client: BleakClientWithServiceCache) -> str | None:
        enter = await self._send_and_recv(client, make_cmd(0x5A, 0x00, b"\x56\x78"), timeout=1.5, retries=1)
        if not enter or enter[1] != 0x00:
            return None
        try:
            res = await self._send_and_recv(client, make_cmd(0xA5, 0xA2), timeout=1.5, retries=1)
            if res and res[1] == 0x00 and res[2]:
                return res[2][1 : 1 + res[2][0]].decode("ascii", errors="replace").strip("\x00 ")
        finally:
            await self._send_and_recv(client, make_cmd(0x5A, 0x00, b"\x00\x00"), timeout=1.0, retries=1)
        return None

    async def async_read_all(self, read_sn: bool = False) -> dict[str, Any]:
        """Read Basic Info (0x03/0x04/0x05), Protection Stats (0xAA), and optional SN (0xA2)."""
        async with self._lock:
            try:
                client = await self._ensure_connected()
                res03 = await self._send_and_recv(client, make_cmd(0xA5, 0x03))
                if not res03 or res03[1] != 0x00:
                    raise JbdBleConnectionError("Failed to read Basic Info (0x03)")
                info = parse_basic_info(res03[2])

                res04 = await self._send_and_recv(client, make_cmd(0xA5, 0x04))
                cells = (
                    [struct.unpack(">H", res04[2][i : i + 2])[0] / 1000.0 for i in range(0, len(res04[2]), 2)]
                    if (res04 and res04[1] == 0x00)
                    else []
                )

                res05 = await self._send_and_recv(client, make_cmd(0xA5, 0x05))
                hw_ver = (
                    res05[2].decode("ascii", errors="replace").strip("\x00 ")
                    if (res05 and res05[1] == 0x00)
                    else None
                )

                res_aa = await self._send_and_recv(client, make_cmd(0xA5, 0xAA), retries=1)
                protect_stats = parse_protect_stats(res_aa[2]) if (res_aa and res_aa[1] == 0x00) else {}

                sn: str | None = None
                if read_sn:
                    sn = await self._read_sn_unlocked(client)

                service_info = bluetooth.async_last_service_info(self.hass, self.mac, connectable=True)
                rssi = service_info.rssi if service_info else None

                return {
                    **info,
                    "cells": cells,
                    "cell_min_v": round(min(cells), 3) if cells else None,
                    "cell_max_v": round(max(cells), 3) if cells else None,
                    "cell_delta_mv": round((max(cells) - min(cells)) * 1000) if cells else None,
                    "hw_version": hw_ver,
                    "protect_stats": protect_stats,
                    "sn": sn,
                    "rssi": rssi,
                }
            except JbdBleError:
                await self._close_unlocked()
                raise
            except Exception as exc:
                await self._close_unlocked()
                raise JbdBleConnectionError(str(exc)) from exc
            finally:
                if not self.persistent:
                    await self._close_unlocked()

    async def async_set_mos(self, chg_on: bool, dsg_on: bool) -> None:
        """Control Charge/Discharge MOS independently via 0xE1."""
        mask = (0x00 if chg_on else 0x01) | (0x00 if dsg_on else 0x02)
        async with self._lock:
            try:
                client = await self._ensure_connected()
                res = await self._send_and_recv(client, make_cmd(0x5A, 0xE1, bytes([0x00, mask])))
                if not res or res[1] != 0x00:
                    raise JbdBleConnectionError("MOS control command (0xE1) failed")
            except JbdBleError:
                await self._close_unlocked()
                raise
            except Exception as exc:
                await self._close_unlocked()
                raise JbdBleConnectionError(str(exc)) from exc
            finally:
                if not self.persistent:
                    await self._close_unlocked()
