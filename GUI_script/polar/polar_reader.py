"""Threaded Polar H10 ECG reader built on the polar-python API.

Bluetooth and asyncio run in a worker thread.  Callbacks are deliberately
small so a GUI can forward their results through a thread-safe queue.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.exc import BleakCharacteristicNotFoundError
from polar_python import PolarDevice
from polar_python.models import ECGData


@dataclass(frozen=True)
class PolarDeviceInfo:
    """A discovered Polar BLE device and its display metadata."""

    name: str
    address: str
    ble_device: BLEDevice = field(repr=False, compare=False)

    @property
    def display_name(self) -> str:
        return f"{self.name}  [{self.address}]"


@dataclass(frozen=True)
class PolarEcgPacket:
    """One ECG notification received from polar-python."""

    sequence: int
    polar_timestamp_ns: int
    received_monotonic_ns: int
    received_wall_ns: int
    samples_uv: tuple[int, ...]


DevicesCallback = Callable[[list[PolarDeviceInfo]], None]
PacketCallback = Callable[[PolarEcgPacket], None]
MessageCallback = Callable[[str], None]


class PolarH10Reader:
    """Scan and stream 130 Hz raw ECG from one Polar H10.

    Only one scan or streaming operation is active at a time.  Public methods
    return immediately; BLE work is performed by a daemon thread.
    """

    SAMPLE_RATE_HZ = 130
    RESOLUTION_BITS = 14
    PMD_SERVICE_UUID = "fb005c80-02e7-f387-1cad-8acd2d8df0c8"

    def __init__(
        self,
        *,
        on_devices: DevicesCallback | None = None,
        on_packet: PacketCallback | None = None,
        on_status: MessageCallback | None = None,
        on_error: MessageCallback | None = None,
        on_stopped: Callable[[], None] | None = None,
    ) -> None:
        self.on_devices = on_devices
        self.on_packet = on_packet
        self.on_status = on_status
        self.on_error = on_error
        self.on_stopped = on_stopped
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._sequence = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def scan(self, timeout: float = 6.0) -> None:
        """Scan for Polar H10 devices without blocking the caller."""
        if self.is_running:
            raise RuntimeError("A Polar scan or connection is already active")
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_scan,
            args=(timeout,),
            name="polar-h10-scan",
            daemon=True,
        )
        self._thread.start()

    def connect_and_stream(self, device: PolarDeviceInfo) -> None:
        """Connect to *device* and start raw ECG streaming."""
        if self.is_running:
            raise RuntimeError("A Polar scan or connection is already active")
        self._stop.clear()
        self._sequence = 0
        self._thread = threading.Thread(
            target=self._run_stream,
            args=(device,),
            name="polar-h10-ecg",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        """Request streaming to stop and wait briefly for disconnection."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def _emit_status(self, message: str) -> None:
        if self.on_status:
            self.on_status(message)

    def _emit_error(self, message: str) -> None:
        if self.on_error:
            self.on_error(message)

    def _run_scan(self, timeout: float) -> None:
        try:
            self._emit_status("Scanning for Polar H10 devices...")
            asyncio.run(self._scan_async(timeout))
        except Exception as exc:
            self._emit_error(f"BLE scan failed: {exc}")
        finally:
            self._thread = None
            if self.on_stopped:
                self.on_stopped()

    async def _scan_async(self, timeout: float) -> None:
        discovered = await BleakScanner.discover(timeout=timeout)
        devices = []
        for ble_device in discovered:
            name = (ble_device.name or "").strip()
            if "POLAR H10" not in name.upper():
                continue
            devices.append(
                PolarDeviceInfo(
                    name=name,
                    address=ble_device.address,
                    ble_device=ble_device,
                )
            )
        devices.sort(key=lambda item: item.display_name)
        if self.on_devices:
            self.on_devices(devices)
        self._emit_status(f"Scan complete: found {len(devices)} Polar H10 device(s)")

    def _run_stream(self, device: PolarDeviceInfo) -> None:
        try:
            asyncio.run(self._stream_async(device))
        except Exception as exc:
            self._emit_error(f"Polar connection/stream failed: {exc}")
        finally:
            self._thread = None
            if self.on_stopped:
                self.on_stopped()

    async def _stream_async(self, device: PolarDeviceInfo) -> None:
        polar: PolarDevice | None = None
        stream_started = False
        try:
            if sys.platform == "win32":
                self._emit_status(
                    "Connection step 1/4: fast connection using the Windows GATT cache..."
                )
                try:
                    polar = await self._connect_windows(device, use_cached_services=True)
                except BleakCharacteristicNotFoundError:
                    self._emit_status(
                        "Windows cache is missing Polar PMD; releasing the cached GATT session..."
                    )
                    # WinRT disconnect returns before the GATT session is fully
                    # released. An immediate uncached reconnect can reuse the
                    # same incomplete session and fail with the same error.
                    await asyncio.sleep(1.5)
                    self._emit_status(
                        "Recovery connection: refreshing the complete Polar GATT service table..."
                    )
                    try:
                        polar = await self._connect_windows(device, use_cached_services=False)
                    except BleakCharacteristicNotFoundError as exc:
                        raise RuntimeError(
                            "Polar PMD ECG service is unavailable after a fresh service query. "
                            "Close any older Polar GUI, Polar Beat, watch, or other app connected "
                            "to the H10, then scan and connect again."
                        ) from exc
            else:
                self._emit_status(f"Connection step 1/4: connecting to {device.name}...")
                polar = PolarDevice(device.ble_device)
                await polar.connect()

            self._emit_status(f"Connected: {device.display_name}")
            self._emit_status(
                "Connection step 2/4: Polar PMD service and notifications are ready"
            )
            first_packet_received = False

            def ecg_callback(data: ECGData) -> None:
                nonlocal first_packet_received
                received_monotonic_ns = time.perf_counter_ns()
                received_wall_ns = time.time_ns()
                packet = PolarEcgPacket(
                    sequence=self._sequence,
                    polar_timestamp_ns=data.timestamp,
                    received_monotonic_ns=received_monotonic_ns,
                    received_wall_ns=received_wall_ns,
                    samples_uv=tuple(data.data),
                )
                self._sequence += 1
                if self.on_packet:
                    self.on_packet(packet)
                if not first_packet_received:
                    first_packet_received = True
                    self._emit_status(
                        f"Connection step 4/4: first ECG packet received "
                        f"({len(packet.samples_uv)} samples); live plotting is active"
                    )

            self._emit_status(
                "Connection step 3/4: sending the 130 Hz ECG configuration and waiting for acknowledgement..."
            )
            await polar.start_ecg_stream(
                ecg_callback=ecg_callback,
                sample_rate=self.SAMPLE_RATE_HZ,
                resolution=self.RESOLUTION_BITS,
            )
            stream_started = True
            if not first_packet_received:
                self._emit_status(
                    "Connection step 3/4: ECG start acknowledged; waiting for the first data packet..."
                )
            while not self._stop.is_set():
                await asyncio.sleep(0.1)
        finally:
            if polar is not None:
                if stream_started:
                    self._emit_status("Stopping the Polar ECG data stream...")
                    with suppress(Exception):
                        await polar.stop_ecg_stream()
                self._emit_status("Disconnecting the Polar Bluetooth connection...")
                with suppress(Exception):
                    await polar.disconnect()
            self._emit_status("Disconnected")

    async def _connect_windows(
        self,
        device: PolarDeviceInfo,
        *,
        use_cached_services: bool,
    ) -> PolarDevice:
        """Connect with a PMD-only service filter and clean up failed attempts."""
        polar = PolarDevice(device.ble_device)
        # polar-python 1.1.1 does not expose Bleak's Windows cache and service
        # filter arguments. Replacing its not-yet-connected client keeps all
        # polar-python protocol handling while avoiding a full GATT enumeration.
        polar._client = BleakClient(  # type: ignore[attr-defined]
            device.ble_device,
            # WinRT cannot reliably combine a stale cache, an uncached refresh,
            # and a service filter. Keep the filter on the fast cached path,
            # but enumerate all services during the recovery path.
            services=[self.PMD_SERVICE_UUID] if use_cached_services else None,
            timeout=30.0,
            winrt={"use_cached_services": use_cached_services},
        )
        try:
            await polar.connect()
        except Exception:
            with suppress(Exception):
                await polar.disconnect()
            raise
        return polar
