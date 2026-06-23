import os
import sys
import time
import serial
import serial.tools.list_ports
import threading
import statistics
import numpy as np
import tkinter as tk
from tkinter import ttk, messagebox

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# Force Matplotlib to use Tkinter backend to prevent COM apartment threading crashes
import matplotlib
matplotlib.use("TkAgg")

# ---------------------------------------------------------
# NEWPORT .NET CLR SETUP
# ---------------------------------------------------------
# Force Windows COM into STA mode to prevent Qt/Tkinter conflicts
sys.coinit_flags = 2 

import clr
strPathDllFolder = os.path.dirname(os.path.abspath(__file__))
sys.path.append(strPathDllFolder)

try:
    clr.AddReference("UsbDllWrap")
    from Newport.USBComm import *
    from System.Text import StringBuilder
    NEWPORT_AVAILABLE = True
except Exception as e:
    print(f"Warning: Could not load Newport DLLs. Error: {e}")
    NEWPORT_AVAILABLE = False

# ---------------------------------------------------------
# MAIN APPLICATION CLASS
# ---------------------------------------------------------
class PhotonScannerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Photon Detector & Raster Scanner")
        self.root.geometry("1000x850")
        
        # Global Hardware State
        self.oUSB = None
        self.device_key = None
        self.esp32_serial = None
        
        # Threading state for Live Monitor
        self.is_monitoring = False
        self.monitor_thread = None

        # Abort flag for raster scan
        self.abort_scan = False

        # Track actual motor offsets so we can always return to center
        self.current_x_offset = 0
        self.current_y_offset = 0
        
        # Build UI instantly
        self.build_hardware_panel()
        self.build_tabs()

    # =========================================================
    # GLOBAL HARDWARE SETUP PANEL
    # =========================================================
    def build_hardware_panel(self):
        hw_frame = ttk.LabelFrame(self.root, text="Hardware Connections")
        hw_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)
        
        # --- NEWPORT CONTROLS ---
        ttk.Label(hw_frame, text="Newport Stage:").grid(row=0, column=0, padx=5, pady=5, sticky="e")
        self.cmb_newport = ttk.Combobox(hw_frame, width=15, state="readonly")
        self.cmb_newport.grid(row=0, column=1, padx=5, pady=5)
        ttk.Button(hw_frame, text="Refresh", command=self.refresh_newport).grid(row=0, column=2, padx=2, pady=5, ipadx=5, ipady=5)
        self.btn_conn_newport = ttk.Button(hw_frame, text="Connect", command=self.connect_newport)
        self.btn_conn_newport.grid(row=0, column=3, padx=2, pady=5, ipadx=5, ipady=5)
        self.btn_disc_newport = ttk.Button(hw_frame, text="Disconnect", command=self.disconnect_newport, state=tk.DISABLED)
        self.btn_disc_newport.grid(row=0, column=4, padx=2, pady=5, ipadx=5, ipady=5)
        self.lbl_stat_newport = ttk.Label(hw_frame, text="Disconnected", foreground="red", width=25)
        self.lbl_stat_newport.grid(row=0, column=5, padx=10, pady=5, sticky="w", ipadx=5, ipady=5)
        
        # --- ESP32 CONTROLS ---
        ttk.Label(hw_frame, text="ESP32 APD (COM):").grid(row=1, column=0, padx=5, pady=5, sticky="e")
        self.cmb_esp32 = ttk.Combobox(hw_frame, width=15, state="readonly")
        self.cmb_esp32.grid(row=1, column=1, padx=5, pady=5)
        ttk.Button(hw_frame, text="Refresh", command=self.refresh_esp32).grid(row=1, column=2, padx=2, pady=5, ipadx=5, ipady=5)
        self.btn_conn_esp32 = ttk.Button(hw_frame, text="Connect", command=self.connect_esp32)
        self.btn_conn_esp32.grid(row=1, column=3, padx=2, pady=5, ipadx=5, ipady=5)
        self.btn_disc_esp32 = ttk.Button(hw_frame, text="Disconnect", command=self.disconnect_esp32, state=tk.DISABLED)
        self.btn_disc_esp32.grid(row=1, column=4, padx=2, pady=5, ipadx=5, ipady=5)
        self.lbl_stat_esp32 = ttk.Label(hw_frame, text="Disconnected", foreground="red", width=25)
        self.lbl_stat_esp32.grid(row=1, column=5, padx=10, pady=5, sticky="w", ipadx=5, ipady=5)
        
        # Populate dropdowns on startup
        self.refresh_newport()
        self.refresh_esp32()

    def refresh_newport(self):
        if not NEWPORT_AVAILABLE:
            self.cmb_newport.set("DLL Not Found")
            return
            
        try:
            temp_usb = USB(True)
            if temp_usb.OpenDevices(0, True):
                table = temp_usb.GetDeviceTable()
                devices = []
                if table.Count > 0:
                    enumerator = table.GetEnumerator()
                    while enumerator.MoveNext():
                        devices.append(str(enumerator.Key))
                self.cmb_newport['values'] = devices
                if devices:
                    self.cmb_newport.set(devices[0])
                else:
                    self.cmb_newport.set("No devices found")
            temp_usb.CloseDevices()
        except Exception as e:
            self.cmb_newport.set("Error scanning")
            print(f"Newport scan error: {e}")

    def refresh_esp32(self):
        ports = [port.device for port in serial.tools.list_ports.comports()]
        self.cmb_esp32['values'] = ports
        if ports:
            self.cmb_esp32.set(ports[0])
        else:
            self.cmb_esp32.set("No COM ports")

    def connect_newport(self):
        target = self.cmb_newport.get()
        if not target or target in ["No devices found", "Error scanning", "DLL Not Found"]:
            messagebox.showwarning("Warning", "Select a valid Newport device first.")
            return
            
        try:
            self.oUSB = USB(True)
            if self.oUSB.OpenDevices(0, True):
                self.device_key = target
                self.lbl_stat_newport.config(text=f"Connected: {self.device_key}", foreground="green")
                self.btn_conn_newport.config(state=tk.DISABLED)
                self.btn_disc_newport.config(state=tk.NORMAL)
            else:
                self.lbl_stat_newport.config(text="Connection Failed", foreground="red")
        except Exception as e:
            self.lbl_stat_newport.config(text=f"Error: {e}", foreground="red")

    def disconnect_newport(self):
        if self.oUSB:
            try:
                self.oUSB.CloseDevices()
            except: pass
        self.oUSB = None
        self.device_key = None
        self.lbl_stat_newport.config(text="Disconnected", foreground="red")
        self.btn_conn_newport.config(state=tk.NORMAL)
        self.btn_disc_newport.config(state=tk.DISABLED)

    def connect_esp32(self):
        port = self.cmb_esp32.get()
        if not port or port == "No COM ports":
            messagebox.showwarning("Warning", "Select a valid COM port first.")
            return
            
        try:
            self.esp32_serial = serial.Serial(port, 115200, timeout=0.05)
            # self.esp32_serial.setDTR(True)
            # self.esp32_serial.setRTS(True)
            # time.sleep(2) # Allow boot
            self.lbl_stat_esp32.config(text=f"Connected: {port}", foreground="green")
            self.btn_conn_esp32.config(state=tk.DISABLED)
            self.btn_disc_esp32.config(state=tk.NORMAL)
        except Exception as e:
            self.lbl_stat_esp32.config(text="Connection Failed", foreground="red")
            messagebox.showerror("Serial Error", str(e))

    def disconnect_esp32(self):
        if self.is_monitoring:
            self.stop_live_monitor()
        if self.esp32_serial and self.esp32_serial.is_open:
            self.esp32_serial.close()
        self.esp32_serial = None
        self.lbl_stat_esp32.config(text="Disconnected", foreground="red")
        self.btn_conn_esp32.config(state=tk.NORMAL)
        self.btn_disc_esp32.config(state=tk.DISABLED)

    # =========================================================
    # TAB CONSTRUCTION
    # =========================================================
    def build_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(expand=True, fill='both', padx=10, pady=5)
        
        self.tab_scan = ttk.Frame(self.notebook)
        self.tab_live = ttk.Frame(self.notebook)
        self.tab_motor = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_scan, text='Raster Scan')
        self.notebook.add(self.tab_live, text='Live APD Monitor')
        self.notebook.add(self.tab_motor, text='Motor Control')

        self.build_scan_tab()
        self.build_live_tab()
        self.build_motor_tab()

    # =========================================================
    # TAB 1: RASTER SCAN 
    # =========================================================
    def build_scan_tab(self):
        control_frame = ttk.LabelFrame(self.tab_scan, text="Scan Parameters")
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)
        
        ttk.Label(control_frame, text="X Steps (nx):").grid(row=0, column=0, padx=5, pady=5)
        self.ent_nx = ttk.Entry(control_frame, width=10)
        self.ent_nx.insert(0, "25")
        self.ent_nx.grid(row=0, column=1, padx=5, pady=5)
        
        ttk.Label(control_frame, text="Y Steps (ny):").grid(row=0, column=2, padx=5, pady=5)
        self.ent_ny = ttk.Entry(control_frame, width=10)
        self.ent_ny.insert(0, "25")
        self.ent_ny.grid(row=0, column=3, padx=5, pady=5)

        ttk.Label(control_frame, text="Step Size:").grid(row=0, column=4, padx=5, pady=5)
        self.ent_step = ttk.Entry(control_frame, width=10)
        self.ent_step.insert(0, "10")
        self.ent_step.grid(row=0, column=5, padx=5, pady=5)
        
        ttk.Label(control_frame, text="Dwell Time (s):").grid(row=0, column=6, padx=5, pady=5)
        self.ent_dwell = ttk.Entry(control_frame, width=10)
        self.ent_dwell.insert(0, "0.1")  # changed to 0.1s to match new sampling rate
        self.ent_dwell.grid(row=0, column=7, padx=5, pady=5)

        # Button row
        btn_frame = ttk.Frame(control_frame)
        btn_frame.grid(row=1, column=0, columnspan=8, pady=10)

        self.btn_scan = ttk.Button(btn_frame, text="▶ Start Raster Scan", command=self.start_scan)
        self.btn_scan.pack(side=tk.LEFT, padx=10)

        # Abort button — red, disabled until scan is running
        self.btn_abort = tk.Button(
            btn_frame,
            text="⏹ Abort & Return to Center",
            command=self.abort_scan_fn,
            bg="red",
            fg="white",
            font=("TkDefaultFont", 10, "bold"),
            state=tk.DISABLED
        )
        self.btn_abort.pack(side=tk.LEFT, padx=10)

        # Status label shown during/after scan
        self.lbl_scan_status = ttk.Label(control_frame, text="", foreground="gray")
        self.lbl_scan_status.grid(row=2, column=0, columnspan=8, pady=2)
        
        self.fig_scan, self.ax_scan = plt.subplots(figsize=(6, 4))
        self.canvas_scan = FigureCanvasTkAgg(self.fig_scan, master=self.tab_scan)
        self.canvas_scan.get_tk_widget().pack(expand=True, fill=tk.BOTH, padx=10, pady=10)

    def abort_scan_fn(self):
        """Set the abort flag — the scan thread checks this and returns to center."""
        self.abort_scan = True
        self.btn_abort.config(state=tk.DISABLED)
        self.lbl_scan_status.config(text="Aborting — returning to center...", foreground="orange")

    def start_scan(self):
        if not self.device_key or not self.oUSB:
            messagebox.showerror("Hardware", "Please connect to the Newport Stage first.")
            return
        if not self.esp32_serial or not self.esp32_serial.is_open:
            messagebox.showerror("Hardware", "Please connect to the ESP32 first.")
            return
        if self.is_monitoring:
            messagebox.showwarning("Busy", "Please stop the Live Monitor before scanning.")
            return

        self.abort_scan = False
        self.btn_scan.config(state=tk.DISABLED)
        self.btn_abort.config(state=tk.NORMAL)
        self.lbl_scan_status.config(text="Scan running...", foreground="blue")
            
        try:
            nx = int(self.ent_nx.get())
            ny = int(self.ent_ny.get())
            step = int(self.ent_step.get())
            dwell = float(self.ent_dwell.get())
        except ValueError:
            messagebox.showerror("Input Error", "Check parameters.")
            self.btn_scan.config(state=tk.NORMAL)
            self.btn_abort.config(state=tk.DISABLED)
            return

        threading.Thread(target=self.run_scan_thread, args=(nx, ny, step, dwell), daemon=True).start()

    def run_scan_thread(self, nx, ny, step, dwell):
        try:
            # self.esp32_serial.reset_input_buffer()
            
            # Setup motors
            self.oUSB.Write(self.device_key, "1VA15")
            self.oUSB.Write(self.device_key, "3VA15")
            self.oUSB.Write(self.device_key, "1AC50")
            self.oUSB.Write(self.device_key, "3AC50")
            
            photon_data = self.grid_relative(nx, ny, dwell, 1, 3, step, self.esp32_serial)

            if self.abort_scan:
                self.root.after(0, lambda: self.lbl_scan_status.config(
                    text="Scan aborted — returned to center.", foreground="red"))
            else:
                self.root.after(0, self.update_scan_plot, photon_data)
                self.root.after(0, lambda: self.lbl_scan_status.config(
                    text="Scan complete.", foreground="green"))
        except Exception as e:
            print(f"Scan failed: {e}")
            self.root.after(0, lambda: self.lbl_scan_status.config(
                text=f"Scan error: {e}", foreground="red"))
        finally:
            self.abort_scan = False
            self.root.after(0, lambda: self.btn_scan.config(state=tk.NORMAL))
            self.root.after(0, lambda: self.btn_abort.config(state=tk.DISABLED))

    def update_scan_plot(self, data):
        self.ax_scan.clear()
        im = self.ax_scan.imshow(data, cmap='viridis', origin='lower')
        self.ax_scan.set_title('Raster Scan APD Counts')
        self.ax_scan.set_xlabel('X Index')
        self.ax_scan.set_ylabel('Y Index')
        if hasattr(self, 'cbar_scan'):
            self.cbar_scan.remove()
        self.cbar_scan = self.fig_scan.colorbar(im, ax=self.ax_scan, label='Photon Counts / sec')
        self.canvas_scan.draw()

    # =========================================================
    # TAB 2: LIVE MONITOR 
    # =========================================================
    def build_live_tab(self):
        control_frame = ttk.Frame(self.tab_live)
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=10)
        
        self.btn_live_start = ttk.Button(control_frame, text="▶ Start Live Monitor", command=self.start_live_monitor)
        self.btn_live_start.pack(side=tk.LEFT, padx=5)
        
        self.btn_live_stop = ttk.Button(control_frame, text="⏹ Stop Monitor", command=self.stop_live_monitor, state=tk.DISABLED)
        self.btn_live_stop.pack(side=tk.LEFT, padx=5)
        
        self.fig_live, self.ax_live = plt.subplots(figsize=(8, 4))
        self.line_live, = self.ax_live.plot([], [], '-', color='red', linewidth=1)
        self.ax_live.set_title("Live APD Counts")
        self.ax_live.set_xlabel("Elapsed Time (s)")
        self.ax_live.set_ylabel("Counts / s")
        self.ax_live.grid(True)
        
        self.canvas_live = FigureCanvasTkAgg(self.fig_live, master=self.tab_live)
        self.canvas_live.get_tk_widget().pack(expand=True, fill=tk.BOTH, padx=10, pady=10)

    def start_live_monitor(self):
        print(">>> START BUTTON CLICKED!", flush=True)
        
        if not self.esp32_serial or not self.esp32_serial.is_open:
            messagebox.showerror("Hardware", "Please connect to the ESP32 APD in the Hardware Panel first.")
            return
            
        self.btn_live_start.config(state=tk.DISABLED)
        self.btn_live_stop.config(state=tk.NORMAL)
        
        self.is_monitoring = True
        self.time_stamps = []
        self.counts_trace = []
        
        try:
            print(">>> ATTEMPTING TO SPAWN THREAD...", flush=True)
            self.monitor_thread = threading.Thread(target=self.live_monitor_thread, daemon=True)
            self.monitor_thread.start()
            print(">>> THREAD SPAWNED SUCCESSFULLY!", flush=True)
            messagebox.showinfo("Thread Status", "Background thread launched successfully!")
        except Exception as e:
            messagebox.showerror("Thread Crash", f"Failed to start thread: {e}")
            
    def stop_live_monitor(self):
        self.is_monitoring = False
        self.btn_live_start.config(state=tk.NORMAL)
        self.btn_live_stop.config(state=tk.DISABLED)

    def live_monitor_thread(self):
        print("We are here")
        raw_buffer = [0, 0, 0, 0, 0]
        total_points_read = 0
        max_points = 1000

        # --- SAMPLING RATE SETTINGS ---
        # ESP32 sends one reading every 10ms (set in firmware: WINDOW_US = 10000)
        # We accumulate readings for 100ms then average them = 1 sample per 0.1s
        ACCUMULATION_WINDOW = 0.1   # seconds — how long to collect before plotting one point
        esp32_int_time_s    = 0.1  # seconds — matches WINDOW_US in firmware (10ms)

        accumulated_counts  = []    # raw readings collected within the current window
        window_start_time   = time.time()

        last_update_time = time.time()
        print(id(self.esp32_serial))
        print("Port:", self.esp32_serial.port)

        while self.is_monitoring:
            try:
                reads_this_cycle = 0
                while self.esp32_serial.in_waiting > 0 and reads_this_cycle < 50:
                    raw_line = self.esp32_serial.readline()
                    reads_this_cycle += 1
                    line_str = raw_line.decode('utf-8', errors='ignore').strip()
                    
                    if line_str:
                        print(f"[DEBUG] Raw String: '{line_str}' | Length: {len(line_str)}", flush=True)
                        try:
                            print(f"Received: '{line_str}'")
                            raw_counts = int(line_str)
                        except ValueError:
                            print(f"Bad line: '{line_str}'")
                            continue

                        # Convert raw counts to cps and add to accumulation buffer
                        cps = raw_counts / esp32_int_time_s
                        accumulated_counts.append(cps)

                # Check if we've collected enough readings for one 0.1s sample
                elapsed = time.time() - window_start_time
                if elapsed >= ACCUMULATION_WINDOW and len(accumulated_counts) > 0:
                    # Average all readings in the window = one smooth data point
                    averaged_cps = statistics.mean(accumulated_counts)

                    raw_buffer.append(averaged_cps)
                    raw_buffer.pop(0)
                    filtered_cps = statistics.median(raw_buffer)

                    current_time = total_points_read * ACCUMULATION_WINDOW
                    total_points_read += 1

                    self.time_stamps.append(current_time)
                    self.counts_trace.append(filtered_cps)

                    if len(self.time_stamps) > max_points:
                        self.time_stamps.pop(0)
                        self.counts_trace.pop(0)

                    # Reset accumulation window
                    accumulated_counts = []
                    window_start_time = time.time()

                # GUI Update at 5 FPS
                if (time.time() - last_update_time) > 0.2 and len(self.time_stamps) > 0:
                    self.root.after(0, self.update_live_plot, list(self.time_stamps), list(self.counts_trace))
                    last_update_time = time.time()
                    
                time.sleep(0.01)
            except serial.SerialException as e:
                print(f"Serial port disconnected: {e}")
                break
            except Exception as e:
                print(f"Unexpected monitor error: {e}")
                time.sleep(0.1)

    def update_live_plot(self, t_data, y_data):
        self.line_live.set_xdata(t_data)
        self.line_live.set_ydata(y_data)
        self.ax_live.set_xlim(t_data[0], t_data[-1] + 0.1)
        current_max = max(y_data) if y_data else 1000
        self.ax_live.set_ylim(0, max(current_max * 1.1, 100))
        self.ax_live.set_title(f"Live APD Counts (Latest: {y_data[-1]:.1f} counts / s)")
        self.canvas_live.draw()


    def build_motor_tab(self):

        main_frame = ttk.Frame(self.tab_motor)
        main_frame.pack(pady=20)

        pos_frame = ttk.LabelFrame(main_frame, text="Current Position")
        pos_frame.pack(fill=tk.X, padx=10, pady=10)

        self.lbl_x_pos = ttk.Label(pos_frame, text="X Position: ---")
        self.lbl_x_pos.pack(anchor="w", padx=10, pady=5)

        self.lbl_y_pos = ttk.Label(pos_frame, text="Y Position: ---")
        self.lbl_y_pos.pack(anchor="w", padx=10, pady=5)

        step_frame = ttk.Frame(main_frame)
        step_frame.pack(pady=10)

        ttk.Label(step_frame, text="Step Size:").pack(side=tk.LEFT)

        self.ent_manual_step = ttk.Entry(step_frame, width=10)
        self.ent_manual_step.insert(0, "10")
        self.ent_manual_step.pack(side=tk.LEFT, padx=5)

        button_frame = ttk.Frame(main_frame)
        button_frame.pack(pady=20)

        ttk.Button(button_frame, text="↑",
                   command=lambda: self.manual_move(3, +1)
        ).grid(row=0, column=1, padx=10, pady=10, ipadx=10, ipady=10)

        ttk.Button(button_frame, text="←",
                   command=lambda: self.manual_move(1, -1)
        ).grid(row=1, column=0, padx=10, pady=10, ipadx=10, ipady=10)

        ttk.Button(button_frame, text="→",
                   command=lambda: self.manual_move(1, +1)
        ).grid(row=1, column=2, padx=10, pady=10, ipadx=10, ipady=10)

        ttk.Button(button_frame, text="↓",
                   command=lambda: self.manual_move(3, -1)
        ).grid(row=2, column=1, padx=10, pady=10, ipadx=10, ipady=10)

        self.update_position_display()

    def manual_move(self, axis, direction):

        if not self.oUSB or not self.device_key:
            messagebox.showerror("Hardware", "Connect Newport stage first.")
            return

        try:
            step = int(self.ent_manual_step.get())
        except ValueError:
            messagebox.showerror("Input Error", "Step size must be an integer.")
            return

        move_amount = direction * step

        def worker():
            try:
                self.oUSB.Write(self.device_key, "1VA15")
                self.oUSB.Write(self.device_key, "3VA15")
                self.oUSB.Write(self.device_key, "1AC50")
                self.oUSB.Write(self.device_key, "3AC50")

                self.move_motor_relative(axis, move_amount)

            except Exception as e:
                print(f"Manual move failed: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def update_position_display(self):

        try:
            if self.oUSB and self.device_key:
                x = self.get_true_position(1)
                y = self.get_true_position(3)

                self.lbl_x_pos.config(text=f"X Position: {x}")
                self.lbl_y_pos.config(text=f"Y Position: {y}")
            else:
                self.lbl_x_pos.config(text="X Position: ---")
                self.lbl_y_pos.config(text="Y Position: ---")
        except Exception:
            pass

        self.root.after(1000, self.update_position_display)


    # =========================================================
    # NEWPORT MOTOR & MATH HELPERS 
    # =========================================================
    def get_true_position(self, axis):
        purge_buffer = StringBuilder(64)
        buffer_not_empty = True
        while buffer_not_empty:
            try:
                self.oUSB.Read(self.device_key, purge_buffer)
                if len(str(purge_buffer)) == 0: buffer_not_empty = False
            except: buffer_not_empty = False

        self.oUSB.Write(self.device_key, f"{axis}TP?")
        time.sleep(0.1) 
        fresh_response = StringBuilder(64)
        self.oUSB.Read(self.device_key, fresh_response)
        return str(fresh_response).strip()

    def move_motor_relative(self, motor_name, loc):
        self.oUSB.Write(self.device_key, f"{motor_name}PR{loc}")
        is_moving = True
        while is_moving:
            time.sleep(0.1)
            self.oUSB.Write(self.device_key, f"{motor_name}MD?")
            response = StringBuilder(64)
            self.oUSB.Read(self.device_key, response)
            if "1" in str(response): is_moving = False
        return True

    def raster_matrix(self, n_x, n_y, each_step):
        x_zero = int(self.get_true_position(1))
        y_zero = int(self.get_true_position(3))
        
        matrix_start_x = x_zero - int(n_x/2) * each_step
        matrix_start_y = y_zero - int(n_y/2) * each_step
        
        matrix_pos_to_scan = np.zeros((n_x, n_y), dtype=dict)
        for i in range(n_x):
            for j in range(n_y):
                matrix_pos_to_scan[i][j] = (0*matrix_start_x + i*each_step, 0*matrix_start_y + j*each_step)
                
        return matrix_pos_to_scan

    def accumulate_counts(self, ser, dwell_time):
        """Collect photon counts for dwell_time seconds and return average cps."""
        ser.reset_input_buffer()
        total_counts = 0
        num_readings = 0
        start_time = time.time()
        esp32_int_time_s = 0.01  # 10ms per ESP32 reading

        while (time.time() - start_time) < dwell_time:
            if ser.in_waiting > 0:
                raw_line = ser.readline()
                try:
                    line = raw_line.decode('utf-8').strip()
                    if line:
                        raw_counts = int(line)
                        cps = raw_counts / esp32_int_time_s
                        if raw_counts <= 1000:
                            total_counts += cps
                            num_readings += 1
                except ValueError:
                    pass

        if num_readings == 0:
            return 0
        return total_counts / num_readings

    def grid_relative(self, n_x, n_y, dwell_time, motor_x, motor_y, each_step, ser):
        matrix_pos = self.raster_matrix(n_x, n_y, each_step)
        photon_data = np.zeros((n_x, n_y))

        # Track actual distance moved from starting center point
        self.current_x_offset = 0
        self.current_y_offset = 0

        # Move to bottom-left corner
        start_x = -int(n_x * each_step / 2)
        start_y = -int(n_y * each_step / 2)
        self.move_motor_relative(motor_x, start_x)
        self.move_motor_relative(motor_y, start_y)
        self.current_x_offset += start_x
        self.current_y_offset += start_y

        try:
            for i in range(n_x):
                for j in range(n_y):
                    # Check abort flag before every single point
                    if self.abort_scan:
                        return photon_data

                    if j == 0 and i == 0:
                        photon_data[i][j] = self.accumulate_counts(ser, dwell_time)
                    elif j == 0 and i != 0:
                        self.move_motor_relative(motor_x, +each_step)
                        self.current_x_offset += each_step
                        self.move_motor_relative(motor_y, -(n_y-1) * each_step)
                        self.current_y_offset -= (n_y - 1) * each_step
                        photon_data[i][j] = self.accumulate_counts(ser, dwell_time)
                    elif j != 0:
                        self.move_motor_relative(motor_y, +each_step)
                        self.current_y_offset += each_step
                        photon_data[i][j] = self.accumulate_counts(ser, dwell_time)

        finally:
            # Always return to center — runs whether scan finished or was aborted
            self.move_motor_relative(motor_x, -self.current_x_offset)
            self.move_motor_relative(motor_y, -self.current_y_offset)
            self.current_x_offset = 0
            self.current_y_offset = 0

        return photon_data

if __name__ == "__main__":
    root = tk.Tk()
    app = PhotonScannerApp(root)
    
    def on_closing():
        print("Shutting down safely...")
        app.is_monitoring = False
        app.disconnect_esp32()
        app.disconnect_newport()
        root.destroy()
        sys.exit(0)
        
    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()

    
    
