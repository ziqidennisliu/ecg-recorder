"""64-bit Polar H10 BLE worker for the multimodal GUI.

The worker owns BLE discovery, the Polar connection, the live 130 Hz ECG
stream, and the CSV recorder.  Commands and events use newline-delimited JSON
so the main GUI does not need to import any Bluetooth dependencies.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
from datetime import datetime
import json
from pathlib import Path
import sys
import threading
import time

from bleak import BleakScanner

from .polar_reader import PolarDeviceInfo, PolarEcgPacket, PolarH10Reader


_stdout_lock = threading.Lock()


def configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def emit(payload: dict) -> None:
    with _stdout_lock:
        print(json.dumps(payload, ensure_ascii=True), flush=True)


async def discover_devices(timeout: float) -> list[PolarDeviceInfo]:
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
    return devices


def device_payload(device: PolarDeviceInfo) -> dict:
    return {
        "name": device.name,
        "address": device.address,
        "display_name": device.display_name,
    }


def probe(timeout: float) -> int:
    try:
        devices = asyncio.run(discover_devices(timeout))
        emit(
            {
                "type": "probe",
                "available": bool(devices),
                "detail": devices[0].display_name if devices else "",
                "devices": [device_payload(device) for device in devices],
            }
        )
        return 0
    except Exception as exc:
        emit({"type": "error", "message": f"BLE scan failed: {exc}"})
        return 1


class PolarCsvRecorder:
    """Write one row per ECG sample with Polar and computer timestamps."""

    SAMPLE_PERIOD_NS = round(1_000_000_000 / PolarH10Reader.SAMPLE_RATE_HZ)

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows_written = 0
        self._file = None
        self._writer = None

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(
            (
                "packet_sequence",
                "sample_index",
                "samples_in_packet",
                "polar_packet_timestamp_ns",
                "estimated_polar_sample_timestamp_ns",
                "pc_received_monotonic_ns",
                "pc_received_wall_ns",
                "estimated_pc_sample_timestamp_ns",
                "estimated_pc_sample_timestamp_iso",
                "ecg_uv",
            )
        )

    def write_packet(self, packet: PolarEcgPacket) -> None:
        if self._writer is None or self._file is None:
            raise RuntimeError("Recorder is not open")
        sample_count = len(packet.samples_uv)
        for index, value in enumerate(packet.samples_uv):
            offset_ns = (sample_count - 1 - index) * self.SAMPLE_PERIOD_NS
            polar_sample_ns = packet.polar_timestamp_ns - offset_ns
            pc_sample_ns = packet.received_wall_ns - offset_ns
            timestamp_iso = datetime.fromtimestamp(
                pc_sample_ns / 1_000_000_000
            ).astimezone().isoformat(timespec="microseconds")
            self._writer.writerow(
                (
                    packet.sequence,
                    index,
                    sample_count,
                    packet.polar_timestamp_ns,
                    polar_sample_ns,
                    packet.received_monotonic_ns,
                    packet.received_wall_ns,
                    pc_sample_ns,
                    timestamp_iso,
                    value,
                )
            )
            self.rows_written += 1
        self._file.flush()

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
        self._file = None
        self._writer = None


class PolarWorker:
    def __init__(self, address: str | None, scan_timeout: float) -> None:
        self.requested_address = address
        self.scan_timeout = scan_timeout
        self.stop_event = threading.Event()
        self.recorder_lock = threading.RLock()
        self.recorder: PolarCsvRecorder | None = None
        self.reader: PolarH10Reader | None = None
        self.last_error: str | None = None
        self.packet_count = 0
        self.sample_count = 0

    def find_device(self) -> PolarDeviceInfo:
        emit({"type": "status", "message": "Scanning for Polar H10..."})
        devices = asyncio.run(discover_devices(self.scan_timeout))
        if not devices:
            raise RuntimeError(
                "No Polar H10 found. Wear the moistened strap and close other apps using it."
            )
        if self.requested_address:
            requested = self.requested_address.casefold()
            for device in devices:
                if device.address.casefold() == requested:
                    return device
            raise RuntimeError(
                f"Previously detected Polar H10 {self.requested_address} was not found."
            )
        return devices[0]

    def close_recorder(self) -> int:
        with self.recorder_lock:
            old, self.recorder = self.recorder, None
            if old is None:
                return 0
            rows = old.rows_written
            old.close()
            return rows

    def on_packet(self, packet: PolarEcgPacket) -> None:
        try:
            with self.recorder_lock:
                if self.recorder is not None:
                    self.recorder.write_packet(packet)
        except Exception as exc:
            rows = self.close_recorder()
            emit({"type": "recording", "active": False, "rows": rows})
            emit({"type": "error", "message": f"Polar CSV write failed: {exc}"})

        self.packet_count += 1
        self.sample_count += len(packet.samples_uv)
        emit(
            {
                "type": "sample",
                "timestamp": packet.received_wall_ns / 1_000_000_000,
                "timestamp_ns": packet.received_wall_ns,
                "received_monotonic_ns": packet.received_monotonic_ns,
                "polar_timestamp_ns": packet.polar_timestamp_ns,
                "sequence": packet.sequence,
                "packet_count": self.packet_count,
                "sample_count": self.sample_count,
                "sample_rate_hz": PolarH10Reader.SAMPLE_RATE_HZ,
                "samples_uv": packet.samples_uv,
            }
        )

    def on_status(self, message: str) -> None:
        emit({"type": "status", "message": message})
        if message.startswith("Connected:"):
            emit(
                {
                    "type": "connected",
                    "device": "polar",
                    "detail": message.removeprefix("Connected:").strip(),
                    "sample_rate_hz": PolarH10Reader.SAMPLE_RATE_HZ,
                }
            )

    def on_error(self, message: str) -> None:
        self.last_error = message
        emit({"type": "error", "message": message})

    def command_loop(self) -> None:
        for line in sys.stdin:
            try:
                command = json.loads(line)
                name = command.get("command")
                if name == "record_start":
                    path = Path(command["path"])
                    self.close_recorder()
                    recorder = PolarCsvRecorder(path)
                    recorder.open()
                    with self.recorder_lock:
                        self.recorder = recorder
                    emit({"type": "recording", "active": True, "path": str(path)})
                elif name == "record_stop":
                    rows = self.close_recorder()
                    emit({"type": "recording", "active": False, "rows": rows})
                elif name == "stop":
                    self.stop_event.set()
                    if self.reader is not None:
                        self.reader.stop()
                    return
                else:
                    emit({"type": "error", "message": f"Unknown command: {name!r}"})
            except Exception as exc:
                emit({"type": "error", "message": f"Command failed: {exc}"})
        self.stop_event.set()

    def run(self) -> int:
        try:
            device = self.find_device()
        except Exception as exc:
            emit({"type": "error", "message": str(exc)})
            return 1

        self.reader = PolarH10Reader(
            on_packet=self.on_packet,
            on_status=self.on_status,
            on_error=self.on_error,
        )
        input_thread = threading.Thread(
            target=self.command_loop,
            name="polar-commands",
            daemon=True,
        )
        input_thread.start()
        self.reader.connect_and_stream(device)
        while not self.stop_event.wait(0.1):
            if not self.reader.is_running:
                break
        self.stop_event.set()
        self.reader.stop()
        rows = self.close_recorder()
        if rows:
            emit({"type": "recording", "active": False, "rows": rows})
        emit({"type": "worker_exit"})
        return 0 if self.last_error is None else 1


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description="Polar H10 ECG JSON worker")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--address")
    parser.add_argument("--scan-timeout", type=float, default=6.0)
    args = parser.parse_args()
    if args.probe:
        return probe(args.scan_timeout)
    return PolarWorker(args.address, args.scan_timeout).run()


if __name__ == "__main__":
    raise SystemExit(main())
