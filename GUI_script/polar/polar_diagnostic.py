"""Print Polar H10 GATT services using an uncached Windows service query."""

from __future__ import annotations

import argparse
import asyncio

from bleak import BleakClient, BleakScanner


PMD_CONTROL_POINT = "fb005c81-02e7-f387-1cad-8acd2d8df0c8"


async def diagnose(address: str | None) -> int:
    if address:
        print(f"Looking for {address}...")
        device = await BleakScanner.find_device_by_address(address, timeout=10.0)
    else:
        print("Looking for a Polar H10...")
        device = await BleakScanner.find_device_by_filter(
            lambda candidate, _advertisement: bool(
                candidate.name and "POLAR H10" in candidate.name.upper()
            ),
            timeout=10.0,
        )
    if device is None:
        print("Device not found.")
        return 1

    print(f"Connecting to {device.name} [{device.address}] with uncached services...")
    async with BleakClient(
        device,
        timeout=30.0,
        winrt={"use_cached_services": False},
    ) as client:
        found_pmd = False
        for service in client.services:
            print(f"SERVICE {service.uuid}")
            for characteristic in service.characteristics:
                print(f"  CHAR {characteristic.uuid} {','.join(characteristic.properties)}")
                if characteristic.uuid.lower() == PMD_CONTROL_POINT:
                    found_pmd = True
        print(f"PMD control point present: {found_pmd}")
        return 0 if found_pmd else 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", help="BLE address shown in the GUI")
    args = parser.parse_args()
    return asyncio.run(diagnose(args.address))


if __name__ == "__main__":
    raise SystemExit(main())
