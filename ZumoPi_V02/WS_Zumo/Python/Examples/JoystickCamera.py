#!/usr/bin/python3
# Joystick teleoperation with the live camera (firmware: Arduino/Examples/Teleoperate).
# Open http://<robot IP>:8500 in a browser. Shows the camera, the measured wheel speeds and
# both batteries: the Pi battery (X1200 UPS) and the Zumo motor battery (sent by Teleoperate.ino).
# Needs zumo_battery.py in the same folder.
import threading
import os
import signal
import serial
import time
import math
import json
import numpy as np
from collections import deque
import logging
import base64

# Suppress Flask/werkzeug HTTP request logging
logging.getLogger('werkzeug').setLevel(logging.ERROR)

# Dash imports
import dash
import dash_daq as daq
from dash import html, dcc
import plotly.graph_objs as go

# Picamera2 and OpenCV imports
from picamera2 import Picamera2
import cv2

from zumo_battery import PiBatteryMonitor, zumo_battery_from_msg, battery_text

# Gauge colours: red below 20 %, yellow below 40 %
GAUGE_COLORS = {"gradient": False, "ranges": {"#d62728": [0, 20], "#ffbf00": [20, 40], "#2ca02c": [40, 100]}}

# Wheel speed meters (mm/s). Joystick commands reach about +/-283 mm/s (200 * sqrt(2)).
SPEED_RANGE = 400
LEFT_COLOR, RIGHT_COLOR = "#1f77b4", "#ff7f0e"   # same colours as the vL / vR plot traces

class ZumoApp:
    def __init__(self, serial_port, external_stylesheets):
        # Open the serial port with the proper baud rate.
        self.ser = serial.Serial(serial_port, 115200)
        self.zumo_angle = 0
        self.zumo_speed = 0
        self.closing_event = threading.Event()
        self.transmit_thread = threading.Thread(target=self.transmit_data)
        self.receive_thread = threading.Thread(target=self.receive_data)
        self.lock = threading.Lock()
        self.last_messages = []

        # Limit plot data to the last 100 measurements.
        self.received_values = deque(maxlen=100)

        # Batteries: the Pi's is read in a background thread, the Zumo's comes in its messages
        self.pi_battery = PiBatteryMonitor(period=2.0)
        self.zumo_battery = (None, None)   # (volts, percent)

        # Wheel speeds (mm/s): measured by the Zumo (vL, vR) and commanded by the joystick
        self.wheel_speeds = (0.0, 0.0)
        self.wheel_commands = (0.0, 0.0)
        self.motion_enabled = None      # reported by the Zumo ("en"): True / False / None = unknown
        self.pending_enable = None      # virtual button A: value to send to the Zumo

        # Initialize Picamera2 with reduced resolution (480x360).
        self.picam2 = Picamera2()
        preview_config = self.picam2.create_preview_configuration({"format": "RGB888", "size": (480, 360)})
        self.picam2.configure(preview_config)
        self.picam2.start()

        # Initialize a variable for fps measurement.
        self.last_frame_time = time.time()

        self.app = dash.Dash(__name__, external_stylesheets=external_stylesheets)
        self.create_layout()

        self.file = open('recorded_messages.txt', 'a')

    def start(self):
        self.transmit_thread.start()
        self.receive_thread.start()
        self.pi_battery.start()
        self.app.run(port=8500, host='0.0.0.0', debug=False, use_reloader=False)

    def transmit_data(self):
        while not self.closing_event.is_set() and self.ser.isOpen:
            with self.lock:
                # Compute joystick components based on current angle and force.
                joy_y = math.sin(math.radians(self.zumo_angle)) * self.zumo_speed * 200
                joy_x = math.cos(math.radians(self.zumo_angle)) * self.zumo_speed * 200

            # Simple mixing: left = joy_y + joy_x, right = joy_y - joy_x.
            left_velocity = joy_y + joy_x
            right_velocity = joy_y - joy_x
            with self.lock:
                self.wheel_commands = (left_velocity, right_velocity)

            # Pack velocities into JSON using keys 'vl' and 'vr'
            command = {"vl": left_velocity, "vr": right_velocity}
            msg = json.dumps(command) + "\n"
            with self.lock:
                enable, self.pending_enable = self.pending_enable, None
            if enable is not None:              # virtual button A clicked in the GUI
                msg = json.dumps({"enable": 1 if enable else 0}) + "\n" + msg
            self.ser.write(msg.encode('ascii'))
            time.sleep(0.1)

    def receive_data(self):
        while not self.closing_event.is_set() and self.ser.isOpen:
            if self.ser.in_waiting > 0:
                c = self.ser.readline().decode("ascii", errors="replace").strip()
                with self.lock:
                    self.last_messages.append(c)
                    if len(self.last_messages) > 10:
                        self.last_messages.pop(0)
                    try:
                        msg = json.loads(c)
                        bat = zumo_battery_from_msg(msg)
                        if bat[0] is not None:
                            self.zumo_battery = bat
                        if "en" in msg:
                            self.motion_enabled = bool(msg["en"])
                        if "vL" in msg and "vR" in msg:
                            self.wheel_speeds = (float(msg["vL"]), float(msg["vR"]))
                    except (ValueError, AttributeError, TypeError):
                        pass
                self.file.write(c + "\n")
            else:
                time.sleep(0.05)

    def create_layout(self):
        # 2 x 2 grid (same parts as Joystick.py, plus the camera):
        #   top row    = camera feed            | joystick (centred)
        #   bottom row = 2 x 2 meters           | wheel speed plot
        #                (Pi battery | Zumo battery, left | right motor speed)
        # The top row is as tall as the camera image, so the top of the plot is on the same
        # horizontal line as the bottom of the camera feed. The bottom row is as tall as the
        # meters, so the plot ends on the same line as the speed meters.
        cell = {'flex': '1', 'minWidth': '0', 'textAlign': 'center'}
        row = {'display': 'flex', 'alignItems': 'center'}
        value_text = {'textAlign': 'center', 'fontSize': '13px', 'fontWeight': 'bold'}
        meter_style = {'height': '150px'}
        self.app.layout = html.Div([
            html.Div([
                # virtual button A: turns motion on/off on the Zumo (like pressing button A)
                html.Button("Motion: ?", id="motion-button", n_clicks=0,
                            style={'flex': '3', 'fontWeight': 'bold'}),
                html.Button("Close", id="close-button", style={'flex': '1'}),
            ], style={'display': 'flex', 'gap': '6px'}),
            html.Div([
                # Top left: camera feed (keeps its 4:3 shape, at most 450 px high)
                html.Img(id="live-image", style={'display': 'block', 'width': '100%', 'maxHeight': '450px',
                                                 'objectFit': 'contain', 'objectPosition': 'center bottom',
                                                 'aspectRatio': '4 / 3'}),
                # Top right: joystick, centred in its cell
                html.Div([
                    daq.Joystick(id='my-joystick', angle=0, size=210),
                    html.Div(id='joystick-output', style={'display': 'none'}),   # angle/force (hidden)
                ], style={'display': 'flex', 'justifyContent': 'center', 'alignItems': 'center'}),
                # Bottom left: meters
                html.Div([
                    html.Div([
                        html.Div([
                            daq.Gauge(id='pi-battery-gauge', label='Pi battery', min=0, max=100, value=0,
                                      units='%', showCurrentValue=False, size=110, color=GAUGE_COLORS),
                            html.Div(id='pi-battery-text', style=value_text),
                        ], style=cell),
                        html.Div([
                            daq.Gauge(id='zumo-battery-gauge', label='Zumo battery', min=0, max=100, value=0,
                                      units='%', showCurrentValue=False, size=110, color=GAUGE_COLORS),
                            html.Div(id='zumo-battery-text', style=value_text),
                        ], style=cell),
                    ], style=row),
                    html.Div([
                        html.Div([
                            dcc.Graph(id='left-speed-meter', config={'displayModeBar': False}, style=meter_style,
                                      figure=self.speed_meter_figure("Left motor", 0, 0, LEFT_COLOR)),
                        ], style=cell),
                        html.Div([
                            dcc.Graph(id='right-speed-meter', config={'displayModeBar': False}, style=meter_style,
                                      figure=self.speed_meter_figure("Right motor", 0, 0, RIGHT_COLOR)),
                        ], style=cell),
                    ], style=row),
                ]),
                # Bottom right: wheel speed plot. Top edge = bottom edge of the camera feed; it fills
                # its cell (absolute position) so the meters alone set the bottom row's height and
                # the plot ends on the same line as the speed meters.
                html.Div([
                    dcc.Graph(id='live-plot', style={'position': 'absolute', 'top': '0', 'bottom': '0',
                                                     'left': '0', 'right': '0'}),
                ], style={'position': 'relative', 'minHeight': '0'}),
            ], style={'display': 'grid', 'gridTemplateColumns': '1fr 1fr', 'gridTemplateRows': 'auto auto'}),
            # Update interval set to 100 ms.
            dcc.Interval(id='interval-component', interval=100, n_intervals=0),
            dcc.Interval(id='battery-interval', interval=1000, n_intervals=0),
            html.Div(id='hidden-div', style={'display': 'none'})
        ])

        self.app.callback(
            [dash.dependencies.Output('pi-battery-gauge', 'value'),
             dash.dependencies.Output('pi-battery-text', 'children'),
             dash.dependencies.Output('zumo-battery-gauge', 'value'),
             dash.dependencies.Output('zumo-battery-text', 'children')],
            [dash.dependencies.Input('battery-interval', 'n_intervals')]
        )(self.update_batteries)

        self.app.callback(
            [dash.dependencies.Output('left-speed-meter', 'figure'),
             dash.dependencies.Output('right-speed-meter', 'figure')],
            [dash.dependencies.Input('interval-component', 'n_intervals')]
        )(self.update_speed_meters)

        self.app.callback(
            dash.dependencies.Output('joystick-output', 'children'),
            [dash.dependencies.Input('my-joystick', 'angle'),
             dash.dependencies.Input('my-joystick', 'force')]
        )(self.update_joystick)

        # Callback to update the live camera stream image.
        self.app.callback(
            dash.dependencies.Output('live-image', 'src'),
            [dash.dependencies.Input('interval-component', 'n_intervals')]
        )(self.update_image)

        self.app.callback(
            dash.dependencies.Output('live-plot', 'figure'),
            [dash.dependencies.Input('interval-component', 'n_intervals')]
        )(self.update_plot)

        self.app.callback(
            dash.dependencies.Output('hidden-div', 'children'),
            [dash.dependencies.Input('close-button', 'n_clicks')]
        )(self.close_button_clicked)

        self.app.callback(
            dash.dependencies.Output('motion-button', 'title'),
            [dash.dependencies.Input('motion-button', 'n_clicks')]
        )(self.motion_button_clicked)

        self.app.callback(
            [dash.dependencies.Output('motion-button', 'children'),
             dash.dependencies.Output('motion-button', 'style')],
            [dash.dependencies.Input('battery-interval', 'n_intervals')]
        )(self.update_motion_button)

    def update_joystick(self, angle, force):
        with self.lock:
            self.zumo_angle = angle if isinstance(angle, (int, float)) else 0
            self.zumo_speed = force if isinstance(force, (int, float)) else 0
        return [f'Angle is {angle}', html.Br(), f'Force is {force}']

    def motion_button_clicked(self, n_clicks):
        """Virtual button A: ask the Zumo to switch motion on/off."""
        if n_clicks:
            with self.lock:
                self.pending_enable = not bool(self.motion_enabled)
        return "Turns motion on/off on the Zumo, like button A"

    def update_motion_button(self, _):
        """Show the motion state the Zumo reports (button A or this GUI)."""
        base = {'flex': '3', 'fontWeight': 'bold'}   # off = plain button, on = green
        with self.lock:
            en = self.motion_enabled
        if en is None:
            return "Motion: unknown (needs the new Teleoperate firmware)", base
        if en:
            return "Motion ON - click to turn off", {**base, 'background': '#2e7d32', 'color': 'white', 'border': 'none'}
        return "Motion OFF - click to turn on", base

    def update_batteries(self, _):
        pi = self.pi_battery.latest
        with self.lock:
            zumo_v, zumo_pct = self.zumo_battery
        pi_text = battery_text(pi["voltage"], pi["percent"], pi["external_power"])
        zumo_text = battery_text(zumo_v, zumo_pct) if zumo_v is not None \
            else "no data (needs the new Teleoperate firmware)"
        return pi["percent"] or 0, pi_text, zumo_pct or 0, zumo_text

    @staticmethod
    def speed_meter_figure(name, v, cmd, color):
        """Wheel speed meter: the coloured line marks the measured speed on a scale centred
        on 0 (grey half = reverse); the big number is the measured speed and the small one
        under it is measured minus the joystick command."""
        fig = go.Figure(go.Indicator(
            mode="gauge+number+delta",
            value=v,
            number={'font': {'size': 18, 'color': color}, 'valueformat': '.0f'},
            delta={'reference': cmd, 'valueformat': '.0f', 'suffix': " vs cmd", 'font': {'size': 10},
                   'increasing': {'color': '#555'}, 'decreasing': {'color': '#555'}},
            title={'text': name + " (mm/s)", 'font': {'size': 13}},
            gauge={
                'axis': {'range': [-SPEED_RANGE, SPEED_RANGE], 'tickvals': [-400, -200, 0, 200, 400]},
                'bar': {'color': 'rgba(0,0,0,0)'},          # no fill from the minimum
                'steps': [{'range': [-SPEED_RANGE, 0], 'color': '#eeeeee'},
                          {'range': [0, SPEED_RANGE], 'color': '#f7f9fc'}],
                'threshold': {'line': {'color': color, 'width': 5}, 'thickness': 1.0,
                              'value': max(-SPEED_RANGE, min(SPEED_RANGE, v))},
            }))
        fig.update_layout(margin={'l': 30, 'r': 30, 't': 45, 'b': 8}, paper_bgcolor='white')
        return fig

    def update_speed_meters(self, _):
        """Measured wheel speeds from the Zumo, compared with the joystick command."""
        if self.closing_event.is_set():
            raise dash.exceptions.PreventUpdate
        with self.lock:
            (v_left, v_right), (c_left, c_right) = self.wheel_speeds, self.wheel_commands
        return (self.speed_meter_figure("Left motor", v_left, c_left, LEFT_COLOR),
                self.speed_meter_figure("Right motor", v_right, c_right, RIGHT_COLOR))

    def update_image(self, n_intervals):
        if self.closing_event.is_set():
            raise dash.exceptions.PreventUpdate
        # Measure current time and compute FPS.
        current_time = time.time()
        dt = current_time - self.last_frame_time
        fps = 1/dt if dt > 0 else 0
        self.last_frame_time = current_time

        # Capture a frame from the camera.
        frame = self.picam2.capture_array()
        height, width, _ = frame.shape

        # Overlay FPS and resolution on the image.
        overlay_text = f"Resolution: {width}x{height} | FPS: {fps:.2f}"
        cv2.putText(frame, overlay_text, (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)

        # Encode the frame as JPEG with quality 50.
        ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 50])
        if not ret:
            return dash.no_update
        jpg_as_text = base64.b64encode(buffer).decode('utf-8')
        return "data:image/jpeg;base64,{}".format(jpg_as_text)

    def update_plot(self, n_intervals):
        if self.closing_event.is_set():
            raise dash.exceptions.PreventUpdate

        try:
            with self.lock:
                last_messages = self.last_messages.copy()

            if last_messages:
                try:
                    data_msg = json.loads(last_messages[-1])
                    values = [data_msg.get("vL", 0), data_msg.get("vR", 0)]
                except Exception:
                    try:
                        values = list(map(float, last_messages[-1].split(',')))
                    except Exception:
                        values = [0, 0]
                self.received_values.append(values)

            if self.received_values:
                data = np.array(self.received_values).T
                variable_names = ["vL", "vR"]
                traces = [
                    go.Scatter(
                        x=list(range(len(data[0]))),
                        y=data[i],
                        mode='lines',
                        name=variable_names[i] if i < len(variable_names) else f'value{i+1}'
                    ) for i in range(len(data))
                ]
                layout = go.Layout(
                    xaxis=dict(range=[0, len(data[0])]),
                    yaxis=dict(range=[min(min(d) for d in data), max(max(d) for d in data)]),
                    margin={'l': 50, 'r': 20, 't': 20, 'b': 40}
                )
            else:
                traces = []
                layout = go.Layout(margin={'l': 50, 'r': 20, 't': 20, 'b': 40})
            return {'data': traces, 'layout': layout}
        except Exception as e:
            logging.error("Error in update_plot: %s", e)
            return {'data': [], 'layout': go.Layout(title='Live Plot Error')}

    def close(self):
        self.closing_event.set()
        self.pi_battery.stop()
        self.file.close()
        self.picam2.stop()

    def close_button_clicked(self, n_clicks):
        if n_clicks is not None and n_clicks > 0:
            self.close()
            time.sleep(1)
            self.stop()

    def stop(self):
        # Werkzeug >= 2.1 has no shutdown hook: stop like Ctrl+C (handled in main())
        os.kill(os.getpid(), signal.SIGINT)

def main():
    external_stylesheets = []   # stylesheet comes from the local assets/ folder (bWLwgP.css): no internet needed
    serial_port = '/dev/ttyAMA10'
    zumo_app = ZumoApp(serial_port, external_stylesheets)

    try:
        zumo_app.start()
    except KeyboardInterrupt:
        print("Ctrl+C detected, stopping the application.")
        zumo_app.close()

if __name__ == "__main__":
    main()
