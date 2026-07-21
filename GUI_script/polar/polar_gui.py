"""Standalone Tkinter GUI for Polar H10 raw ECG acquisition."""

from __future__ import annotations

import csv
import queue
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    from .polar_reader import PolarDeviceInfo, PolarEcgPacket, PolarH10Reader
except ImportError:  # Allow direct execution from this directory.
    from polar_reader import PolarDeviceInfo, PolarEcgPacket, PolarH10Reader


class PolarCsvRecorder:
    """Write one CSV row per ECG sample while retaining packet timing."""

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
                "estimated_sample_timestamp_ns",
                "pc_received_monotonic_ns",
                "pc_received_wall_ns",
                "ecg_uv",
            )
        )

    def write_packet(self, packet: PolarEcgPacket) -> None:
        if self._writer is None or self._file is None:
            raise RuntimeError("Recorder is not open")
        sample_count = len(packet.samples_uv)
        for index, value in enumerate(packet.samples_uv):
            # Polar PMD timestamps identify the latest sample in a frame.  Keep
            # the original packet timestamp as well as this derived sample time.
            estimated_timestamp = packet.polar_timestamp_ns - (
                sample_count - 1 - index
            ) * self.SAMPLE_PERIOD_NS
            self._writer.writerow(
                (
                    packet.sequence,
                    index,
                    sample_count,
                    packet.polar_timestamp_ns,
                    estimated_timestamp,
                    packet.received_monotonic_ns,
                    packet.received_wall_ns,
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


class PolarH10GUI(tk.Tk):
    DISPLAY_SECONDS = 10
    MAX_POINTS = PolarH10Reader.SAMPLE_RATE_HZ * DISPLAY_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.title("Polar H10 Raw ECG Test")
        self.geometry("1000x720")
        self.minsize(780, 580)

        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.devices: dict[str, PolarDeviceInfo] = {}
        self.reader = PolarH10Reader(
            on_devices=lambda items: self.events.put(("devices", items)),
            on_packet=lambda packet: self.events.put(("packet", packet)),
            on_status=lambda text: self.events.put(("status", text)),
            on_error=lambda text: self.events.put(("error", text)),
            on_stopped=lambda: self.events.put(("worker_stopped", None)),
        )
        self.recorder: PolarCsvRecorder | None = None
        self.recorder_lock = threading.Lock()
        self.ecg_points: deque[int] = deque(maxlen=self.MAX_POINTS)
        self.packet_count = 0
        self.sample_count = 0
        self.first_packet_monotonic_ns: int | None = None
        self.samples_at_rate_start = 0
        self.connected = False
        self.closing = False

        self.device_var = tk.StringVar()
        self.output_var = tk.StringVar(value=self._default_output())
        self.status_var = tk.StringVar(value="Not connected")
        self.recording_var = tk.StringVar(value="Recording: off")
        self.packet_var = tk.StringVar(value="0")
        self.sample_var = tk.StringVar(value="0")
        self.rate_var = tk.StringVar(value="--")
        self.latest_var = tk.StringVar(value="--")

        self._build_widgets()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(40, self._poll_events)

    @staticmethod
    def _default_output() -> str:
        return str(Path("data") / f"polar_ecg_{datetime.now():%Y%m%d_%H%M%S}.csv")

    def _build_widgets(self) -> None:
        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)

        device_frame = ttk.LabelFrame(root, text="Polar H10 BLE device", padding=10)
        device_frame.pack(fill="x")
        ttk.Label(device_frame, text="Device").grid(row=0, column=0, sticky="w")
        self.device_combo = ttk.Combobox(
            device_frame,
            textvariable=self.device_var,
            state="readonly",
            width=54,
        )
        self.device_combo.grid(row=0, column=1, sticky="ew", padx=8)
        self.scan_button = ttk.Button(device_frame, text="Scan", command=self.scan_devices)
        self.scan_button.grid(row=0, column=2, padx=(0, 8))
        self.connect_button = ttk.Button(
            device_frame, text="Connect + stream ECG", command=self.connect_device, state="disabled"
        )
        self.connect_button.grid(row=0, column=3, padx=(0, 8))
        self.disconnect_button = ttk.Button(
            device_frame, text="Disconnect", command=self.disconnect_device, state="disabled"
        )
        self.disconnect_button.grid(row=0, column=4)
        device_frame.columnconfigure(1, weight=1)

        output_frame = ttk.LabelFrame(root, text="Recording", padding=10)
        output_frame.pack(fill="x", pady=(10, 0))
        ttk.Label(output_frame, text="CSV output").grid(row=0, column=0, sticky="w")
        ttk.Entry(output_frame, textvariable=self.output_var).grid(
            row=0, column=1, sticky="ew", padx=8
        )
        ttk.Button(output_frame, text="Browse", command=self.choose_output).grid(row=0, column=2)
        self.start_button = ttk.Button(
            output_frame, text="Start recording", command=self.start_recording, state="disabled"
        )
        self.start_button.grid(row=0, column=3, padx=(12, 8))
        self.stop_button = ttk.Button(
            output_frame, text="Stop recording", command=self.stop_recording, state="disabled"
        )
        self.stop_button.grid(row=0, column=4)
        output_frame.columnconfigure(1, weight=1)

        status_line = ttk.Frame(root)
        status_line.pack(fill="x", pady=10)
        ttk.Label(status_line, textvariable=self.status_var).pack(side="left")
        ttk.Label(status_line, textvariable=self.recording_var).pack(side="right")

        metrics = ttk.Frame(root)
        metrics.pack(fill="x", pady=(0, 10))
        self._metric(metrics, "Packets", self.packet_var, 0)
        self._metric(metrics, "ECG samples", self.sample_var, 1)
        self._metric(metrics, "Average rate (Hz)", self.rate_var, 2)
        self._metric(metrics, "Latest ECG (µV)", self.latest_var, 3)
        for column in range(4):
            metrics.columnconfigure(column, weight=1)

        plot_frame = ttk.LabelFrame(
            root, text=f"Raw ECG — latest {self.DISPLAY_SECONDS} seconds at 130 Hz", padding=6
        )
        plot_frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(plot_frame, background="#10151c", height=330, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.draw_plot())

        ttk.Label(root, text="Log").pack(anchor="w", pady=(10, 2))
        self.log_box = scrolledtext.ScrolledText(root, height=7, state="disabled")
        self.log_box.pack(fill="both")

    @staticmethod
    def _metric(parent, title: str, variable: tk.StringVar, column: int) -> None:
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 5, 0))
        ttk.Label(frame, textvariable=variable, font=("Segoe UI", 17, "bold")).pack()

    def log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{datetime.now():%H:%M:%S}  {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def scan_devices(self) -> None:
        if self.reader.is_running:
            return
        self.devices.clear()
        self.device_combo.configure(values=())
        self.device_var.set("")
        self.scan_button.configure(state="disabled")
        self.connect_button.configure(state="disabled")
        try:
            self.reader.scan()
        except Exception as exc:
            self.scan_button.configure(state="normal")
            messagebox.showerror("Polar scan", str(exc))

    def connect_device(self) -> None:
        display_name = self.device_var.get()
        device = self.devices.get(display_name)
        if device is None:
            messagebox.showinfo("Polar H10", "Scan and select a Polar H10 first.")
            return
        self.ecg_points.clear()
        self.packet_count = 0
        self.sample_count = 0
        self.first_packet_monotonic_ns = None
        self.samples_at_rate_start = 0
        self.packet_var.set("0")
        self.sample_var.set("0")
        self.rate_var.set("--")
        self.latest_var.set("--")
        self.scan_button.configure(state="disabled")
        self.connect_button.configure(state="disabled")
        self.disconnect_button.configure(state="normal")
        try:
            self.reader.connect_and_stream(device)
        except Exception as exc:
            self._set_disconnected_controls()
            messagebox.showerror("Polar connection", str(exc))

    def disconnect_device(self) -> None:
        self.stop_recording()
        self.status_var.set("Disconnecting...")
        self.disconnect_button.configure(state="disabled")
        self.reader.stop()

    def choose_output(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save Polar ECG CSV",
            defaultextension=".csv",
            filetypes=(("CSV files", "*.csv"), ("All files", "*.*")),
            initialfile=Path(self.output_var.get()).name,
        )
        if path:
            self.output_var.set(path)

    def start_recording(self) -> None:
        if not self.connected:
            messagebox.showinfo("Polar H10", "Connect and start ECG streaming first.")
            return
        if self.recorder is not None:
            return
        try:
            output = self.output_var.get().strip()
            if not output:
                raise ValueError("Choose a CSV output path")
            recorder = PolarCsvRecorder(Path(output))
            recorder.open()
            with self.recorder_lock:
                self.recorder = recorder
        except Exception as exc:
            messagebox.showerror("Polar recording", str(exc))
            return
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.recording_var.set(f"Recording: {recorder.path.name}")
        self.log(f"Recording started: {recorder.path.resolve()}")

    def stop_recording(self) -> None:
        with self.recorder_lock:
            recorder, self.recorder = self.recorder, None
            if recorder is not None:
                recorder.close()
        if recorder is not None:
            self.log(f"Recording stopped: {recorder.rows_written} ECG samples saved")
        self.start_button.configure(state="normal" if self.connected else "disabled")
        self.stop_button.configure(state="disabled")
        self.recording_var.set("Recording: off")

    def _poll_events(self) -> None:
        redraw = False
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "devices":
                items = value
                self.devices = {item.display_name: item for item in items}
                names = tuple(self.devices)
                self.device_combo.configure(values=names)
                if names:
                    self.device_var.set(names[0])
                    self.connect_button.configure(state="normal")
            elif kind == "packet":
                packet = value
                self._handle_packet(packet)
                redraw = True
            elif kind == "status":
                text = str(value)
                self.status_var.set(text)
                self.log(text)
                if text.startswith("Connected:"):
                    self.connected = True
                    self.start_button.configure(state="disabled")
                elif text.startswith("Connection step 4/4:"):
                    self.start_button.configure(state="normal")
                elif text == "Disconnected":
                    self.connected = False
                    self.stop_recording()
            elif kind == "error":
                text = str(value)
                self.status_var.set(f"Error: {text}")
                self.log(f"ERROR: {text}")
                self.connected = False
                self.stop_recording()
            elif kind == "worker_stopped":
                if not self.connected:
                    self._set_disconnected_controls()
                elif not self.reader.is_running:
                    self.connected = False
                    self.stop_recording()
                    self._set_disconnected_controls()
        if redraw:
            self.draw_plot()
        if not self.closing:
            self.after(40, self._poll_events)

    def _handle_packet(self, packet: PolarEcgPacket) -> None:
        if self.first_packet_monotonic_ns is None:
            self.first_packet_monotonic_ns = packet.received_monotonic_ns
            self.samples_at_rate_start = self.sample_count + len(packet.samples_uv)
        self.packet_count += 1
        self.sample_count += len(packet.samples_uv)
        self.ecg_points.extend(packet.samples_uv)
        self.packet_var.set(str(self.packet_count))
        self.sample_var.set(str(self.sample_count))
        if packet.samples_uv:
            self.latest_var.set(str(packet.samples_uv[-1]))
        elapsed = (packet.received_monotonic_ns - self.first_packet_monotonic_ns) / 1_000_000_000
        if elapsed > 0.5:
            samples_during_interval = self.sample_count - self.samples_at_rate_start
            self.rate_var.set(f"{samples_during_interval / elapsed:.1f}")
        try:
            with self.recorder_lock:
                if self.recorder is not None:
                    self.recorder.write_packet(packet)
        except Exception as exc:
            self.log(f"ERROR: CSV write failed: {exc}")
            self.stop_recording()

    def _set_disconnected_controls(self) -> None:
        self.connected = False
        self.scan_button.configure(state="normal")
        self.disconnect_button.configure(state="disabled")
        self.connect_button.configure(state="normal" if self.devices else "disabled")
        self.start_button.configure(state="disabled")

    def draw_plot(self) -> None:
        self.canvas.delete("all")
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 10 or height < 10:
            return
        for fraction in (0.25, 0.5, 0.75):
            y = height * fraction
            self.canvas.create_line(0, y, width, y, fill="#253140")
        points = list(self.ecg_points)
        if len(points) < 2:
            self.canvas.create_text(
                width / 2,
                height / 2,
                text="Scan, connect, and wait for ECG data",
                fill="#8a98a8",
            )
            return
        low, high = min(points), max(points)
        span = max(1, high - low)
        padding = span * 0.08
        low -= padding
        high += padding
        span = high - low
        margin = 10
        coordinates = []
        for index, value in enumerate(points):
            x = margin + index * (width - margin * 2) / max(1, len(points) - 1)
            y = height - margin - (value - low) * (height - margin * 2) / span
            coordinates.extend((x, y))
        self.canvas.create_line(*coordinates, fill="#38d9a9", width=1.5, smooth=False)
        self.canvas.create_text(
            8,
            8,
            anchor="nw",
            text=f"visible range: {min(points)} to {max(points)} µV",
            fill="#c8d1dc",
        )

    def on_close(self) -> None:
        self.closing = True
        self.stop_recording()
        self.reader.stop()
        self.destroy()


if __name__ == "__main__":
    PolarH10GUI().mainloop()
