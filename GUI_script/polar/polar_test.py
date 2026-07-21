"""Dependency and BLE scan smoke test for the Polar H10 environment."""

from __future__ import annotations

import asyncio

from bleak import BleakScanner
import polar_python


async def main() -> None:
    print(f"polar-python loaded from: {polar_python.__file__}")
    print("Scanning for Polar H10 for 6 seconds...")
    devices = await BleakScanner.discover(timeout=6.0)
    matches = [item for item in devices if "POLAR H10" in (item.name or "").upper()]
    if not matches:
        print("No Polar H10 found. Check battery, strap contact, Bluetooth, and other connected apps.")
        return
    for item in matches:
        print(f"Found: {item.name} [{item.address}]")


if __name__ == "__main__":
    asyncio.run(main())
