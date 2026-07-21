# Polar H10 ECG test GUI

This standalone Windows test tool uses the `polar-python` API directly. It
scans for a Polar H10, connects over BLE, streams raw 130 Hz ECG, plots the
latest 10 seconds, and records one CSV row per ECG sample.

## Environment

The environment created for this project is named `polar_h10_gui`:

```powershell
conda activate polar_h10_gui
```

To reproduce it on another computer:

```powershell
conda env create -f GUI_script/polar/environment.yml
```

## Run

From the project root:

```powershell
python GUI_script/polar/polar_test.py
python GUI_script/polar/polar_gui.py
```

In the GUI, click **Scan**, select the H10, and click **Connect + stream ECG**.
Live display begins immediately after connection. Choose a CSV path and click
**Start recording** when data should be saved.

## Combined GUI

`GUI.py` launches `GUI_script.polar.polar_worker` with the absolute Python path
of this environment, so Conda activation is not required. In the combined GUI,
Polar is scanned from the top device bar. Check `Polar H10` to connect and begin
the live raw-ECG preview. `Start experiment` and `Stop experiment` control only
the CSV file at `data/<subject>/<experiment>/polar/polar_ecg.csv`; the preview
continues until the Polar checkbox is cleared.

The H10 must be awake and worn on a moistened strap. Close Polar Beat and other
applications that may already hold a BLE connection to the sensor.

On Windows the reader first attempts a fast cached connection restricted to the
Polar PMD service. If the Windows cache omits the ECG characteristics, it cleans
up that attempt and automatically retries with a complete uncached service query.
The GUI log shows each connection, configuration, first-packet, and disconnect
stage so a slow operation is visible instead of appearing to hang.

For connection diagnostics and a full service listing:

```powershell
python GUI_script/polar/polar_diagnostic.py --address "AA:BB:CC:DD:EE:FF"
```
