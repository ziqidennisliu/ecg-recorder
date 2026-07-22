# ECG Recorder

ECG Recorder is a standalone Windows application for acquiring, displaying, and saving raw ECG samples from a Polar H10 chest-strap sensor. The application was extracted from a larger data-acquisition project and can be run either from source or as the prebuilt `dist/Polar_GUI.exe` executable.

Download the packaged application from the [latest GitHub release](https://github.com/ziqidennisliu/ecg-recorder/releases/latest).

## 1. Technical approach and operating principle

The acquisition path is:

```text
Tkinter GUI -> worker thread / asyncio -> Bleak -> Windows WinRT BLE
             -> polar-python -> Polar PMD service -> Polar H10
```

- The GUI scans for Bluetooth Low Energy devices whose names contain `POLAR H10`.
- `polar-python` starts the Polar Measurement Data (PMD) ECG stream at **130 Hz** and **14-bit resolution**.
- BLE callbacks run in a background asyncio thread. A thread-safe queue transfers data to the Tkinter main thread, keeping the interface responsive.
- The graph displays approximately the latest 10 seconds of ECG data.
- The application first attempts a fast connection using the Windows GATT cache. If the PMD characteristic is missing, it disconnects and retries once with an uncached service discovery.
- Each BLE frame carries a Polar device timestamp for its latest sample. The application estimates timestamps for the earlier samples in that frame by stepping backwards at `1 / 130 s`, and also records the PC monotonic and wall-clock receive timestamps.
- Each CSV row represents one ECG sample and includes packet/sample indices, device and PC timestamps, and `ecg_uv`.

### Software and API provenance

The implementation was developed around the following projects and APIs:

- [polar-python on PyPI](https://pypi.org/project/polar-python/) (`1.1.1`) and its [source repository](https://github.com/zHElEARN/polar-python): the direct high-level Polar dependency. This project uses `PolarDevice`, `ECGData`, `start_ecg_stream(...)`, and `stop_ecg_stream()`.
- [Bleak](https://github.com/hbldh/bleak) (`3.0.2`): the direct cross-platform BLE dependency. This project uses `BleakScanner.discover`, `BleakClient`, `BleakCharacteristicNotFoundError`, service filtering, and the Windows WinRT `use_cached_services` option.
- [Polar BLE SDK](https://github.com/polarofficial/polar-ble-sdk) and its [Polar H10 documentation](https://github.com/polarofficial/polar-ble-sdk/blob/master/documentation/products/PolarH10.md): official protocol and device-capability references. The SDK is **not** imported or bundled by this Python application.
- Python standard-library `asyncio`, `threading`, `queue`, and Tkinter provide asynchronous I/O, worker isolation, GUI messaging, and the desktop interface.

The dependency versions are intentionally pinned in `requirements.txt` because the application includes compatibility handling for the APIs and Windows BLE behavior of these versions.

### Supported device

This application targets the [Polar H10 Heart Rate Sensor](https://www.polar.com/us-en/sensors/h10-heart-rate-sensor). Polar's official product page documents Bluetooth Low Energy connectivity and the chest-strap form factor; the official Polar BLE SDK documentation describes H10 ECG output in microvolts at 130 Hz.

## 2. Project structure

```text
ecg-recorder/
|-- GUI_script/polar/
|   |-- polar_reader.py       # BLE scan, connection, recovery, and PMD ECG stream
|   |-- polar_gui.py          # Tkinter GUI, live plot, and CSV recording
|   |-- polar_diagnostic.py   # BLE/GATT diagnostic utility
|   |-- polar_test.py         # Minimal command-line scan test
|   |-- polar_worker.py       # JSON worker retained for integrated use
|   `-- environment.yml       # Original Conda environment description
|-- packaging/
|   |-- standalone_gui_launcher.py
|   `-- tk_runtime.py         # Tcl/Tk preparation for the frozen application
|-- dist/
|   `-- Polar_GUI.exe         # Prebuilt Windows executable
|-- run_gui.py                # Source entry point
|-- build_exe.ps1             # 64-bit PyInstaller build script
|-- requirements.txt          # Pinned Python dependencies
`-- README.md
```

Generated CSV data, virtual environments, and build caches are excluded from Git. The executable is also published as a GitHub Release asset for convenient download.

## 3. Using the prebuilt executable

### Before starting

1. Use a Windows computer with Bluetooth Low Energy enabled.
2. Attach the Polar H10 connector to the strap, moisten the electrode areas, and wear the strap firmly against the skin. This wakes the sensor and improves electrode contact.
3. Close Polar Beat, watches, phones, diagnostic utilities, and any other application that may already be connected to the H10. Another client can prevent access to the PMD ECG stream.
4. Choose a writable output location. Do not record into a protected system directory.

### Recording

1. Download the release asset or open `dist/Polar_GUI.exe` from the local repository.
2. Click **Scan** and wait for the BLE scan to finish (normally about six seconds).
3. Select the H10 and click **Connect + stream ECG**.
4. Wait until the first-packet message and live waveform appear.
5. Confirm or change **CSV output**, then click **Start recording**.
6. Click **Stop recording** to close the CSV cleanly, then click **Disconnect** before exiting.

The default output directory is `data/` under the application's current working directory.

### After use

Detach the connector from the strap to avoid unnecessary battery drain, and rinse/care for the strap according to the [Polar H10 user manual](https://support.polar.com/e_manuals/h10-heart-rate-sensor/polar-h10-user-manual-english/manual.pdf).

## 4. Running from source and building the executable

Python 3.11 is recommended.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_gui.py
```

Build the standalone executable with:

```powershell
.\build_exe.ps1
```

The build output is `dist/Polar_GUI.exe`.

## 5. CSV fields

| Field | Meaning |
| --- | --- |
| `packet_sequence` | Sequential BLE ECG packet number assigned by the application |
| `sample_index` | Sample position within the current packet |
| `samples_in_packet` | Total ECG samples contained in the packet |
| `polar_packet_timestamp_ns` | Polar timestamp carried by the packet; identifies its latest sample |
| `estimated_sample_timestamp_ns` | Per-sample Polar timestamp estimated at 130 Hz |
| `pc_received_monotonic_ns` | PC monotonic-clock time when the packet was received |
| `pc_received_wall_ns` | PC wall-clock time when the packet was received |
| `ecg_uv` | ECG sample amplitude in microvolts |

## 6. Troubleshooting and safety notes

- **H10 is not found:** make sure the strap is worn and moist, move it closer to the PC, and repeat the scan.
- **Connection or PMD service fails:** close every other Polar/BLE client, wait several seconds, and reconnect. The application automatically performs one uncached GATT discovery retry.
- **Failure persists on Windows:** disconnect the application, remove the H10 from Windows Bluetooth settings if it was previously paired/cached, restart Bluetooth, and scan again.
- **Waveform is noisy:** check strap position and electrode moisture, and reduce movement and nearby electrical interference.
- **CSV cannot be created:** select a user-writable directory and ensure the file is not open in another program.

This software is intended for research and engineering data acquisition. It is not a certified medical device and must not be used for diagnosis or clinical decision-making.

## References

- [Polar H10 product page](https://www.polar.com/us-en/sensors/h10-heart-rate-sensor)
- [Polar H10 user manual](https://support.polar.com/e_manuals/h10-heart-rate-sensor/polar-h10-user-manual-english/manual.pdf)
- [polar-python package](https://pypi.org/project/polar-python/)
- [polar-python repository](https://github.com/zHElEARN/polar-python)
- [Bleak repository](https://github.com/hbldh/bleak)
- [Official Polar BLE SDK](https://github.com/polarofficial/polar-ble-sdk)
- [Official Polar H10 BLE SDK documentation](https://github.com/polarofficial/polar-ble-sdk/blob/master/documentation/products/PolarH10.md)
