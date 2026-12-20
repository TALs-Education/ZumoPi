#!/usr/bin/python3
# Camera stream + high resolution capture.
# Open http://<robot IP>:8500 in a browser.
#  - Live stream: small, JPEG-compressed frames for a high frame rate (same field of view as
#    the captures, 16:9).
#  - Capture buttons: take one still at a higher resolution (1920 x 1080, 1280 x 720 or 640 x 360)
#    and save it as <name>_<date>_<time>.jpg/.png in the storage folder.
#    Default folder: ~/WS_Zumo/Captures (created automatically).
#  - Pi battery gauge (X1200 UPS). Needs zumo_battery.py in the same folder.
# No Zumo firmware is needed for this example.
import os
import re
import signal
import threading
import time
import base64
import logging
from datetime import datetime

# Suppress Flask/werkzeug HTTP request logging
logging.getLogger('werkzeug').setLevel(logging.ERROR)

# Dash imports
import dash
import dash_daq as daq
from dash import html, dcc

# Picamera2 and OpenCV imports
from picamera2 import Picamera2
import cv2

from zumo_battery import PiBatteryMonitor, battery_text

# ---------------------------------------------------------------- settings
STREAM_SIZE = (768, 432)          # live stream (16:9, same view as the captures)
STREAM_JPEG_QUALITY = 50          # stronger compression = higher frame rate in the browser
STREAM_INTERVAL_MS = 100          # browser asks for a new frame every 100 ms (up to 10 fps)
CAPTURE_JPEG_QUALITY = 95
DEFAULT_FOLDER = os.path.expanduser("~/WS_Zumo/Captures")
DEFAULT_NAME = "capture"
# Capture settings: one button per resolution (width, height), all 16:9 like the stream
CAPTURE_SETTINGS = [
    ("fhd", "Full HD 1920 x 1080", (1920, 1080)),
    ("hd",  "HD 1280 x 720",       (1280, 720)),
    ("sd",  "640 x 360",           (640, 360)),
]
GAUGE_COLORS = {"gradient": False, "ranges": {"#d62728": [0, 20], "#ffbf00": [20, 40], "#2ca02c": [40, 100]}}


class CameraApp:
    def __init__(self, external_stylesheets):
        os.makedirs(DEFAULT_FOLDER, exist_ok=True)

        # Camera: a small stream configuration; captures switch to a still mode briefly.
        self.picam2 = Picamera2()
        self.stream_config = self.picam2.create_video_configuration(
            main={"format": "RGB888", "size": STREAM_SIZE})
        self.picam2.configure(self.stream_config)
        self.picam2.start()
        self.enable_autofocus()
        self.camera_lock = threading.Lock()                       # stream and capture share the camera

        self.last_frame_time = time.time()
        self.fps = 0.0
        self.closing_event = threading.Event()

        self.pi_battery = PiBatteryMonitor(period=2.0)

        self.app = dash.Dash(__name__, external_stylesheets=external_stylesheets)
        self.create_layout()

    def enable_autofocus(self):
        """Continuous autofocus on cameras that have it (Camera Module 3)."""
        try:
            from libcamera import controls
            self.picam2.set_controls({"AfMode": controls.AfModeEnum.Continuous})
        except Exception:
            pass   # fixed-focus camera

    def start(self):
        self.pi_battery.start()
        self.app.run(port=8500, host='0.0.0.0', debug=False, use_reloader=False)

    # ------------------------------------------------------------ layout
    def create_layout(self):
        label = {'fontSize': '13px', 'fontWeight': 'bold', 'marginTop': '10px'}
        field = {'width': '100%', 'boxSizing': 'border-box'}
        button = {'width': '100%', 'marginBottom': '6px', 'padding': '0', 'height': '38px'}
        capture_buttons = [html.Button(text, id=f"capture-{key}", n_clicks=0, style=button)
                           for key, text, _ in CAPTURE_SETTINGS]

        self.app.layout = html.Div([
            html.Button("Close", id="close-button", style={'width': '100%'}),
            html.Div([
                # Left: live stream and the last captured image
                html.Div([
                    html.Img(id="live-image", style={'display': 'block', 'width': '100%',
                                                     'aspectRatio': '16 / 9', 'objectFit': 'contain',
                                                     'background': '#000'}),
                    html.Div(id='stream-info', style={'fontSize': '12px', 'color': '#666', 'marginTop': '4px'}),
                    # Last captured image, under the stream
                    html.Div("Last capture", style={'fontSize': '13px', 'fontWeight': 'bold', 'marginTop': '10px'}),
                    html.Img(id='capture-thumb', style={'display': 'block', 'width': '100%', 'aspectRatio': '16 / 9',
                                                        'objectFit': 'contain', 'background': '#f2f2f2'}),
                ], style={'flex': '2', 'minWidth': '0'}),
                # Right: Pi battery + capture controls
                html.Div([
                    html.Div([
                        daq.Gauge(id='pi-battery-gauge', label='Pi battery', min=0, max=100, value=0,
                                  units='%', showCurrentValue=False, size=130, color=GAUGE_COLORS),
                        html.Div(id='pi-battery-text', style={'textAlign': 'center', 'fontSize': '13px',
                                                              'fontWeight': 'bold'}),
                    ], style={'textAlign': 'center'}),
                    html.Div("Image name", style=label),
                    dcc.Input(id='capture-name', type='text', value=DEFAULT_NAME, debounce=True, style=field),
                    html.Div("Storage folder", style=label),
                    dcc.Input(id='capture-folder', type='text', value=DEFAULT_FOLDER, debounce=True, style=field),
                    html.Div("Format", style=label),
                    dcc.RadioItems(id='capture-format', options=[{'label': ' JPG', 'value': 'jpg'},
                                                                 {'label': ' PNG (no compression, larger)', 'value': 'png'}],
                                   value='jpg', inline=True, style={'fontSize': '13px'}),
                    html.Div("Capture", style=label),
                    html.Div(capture_buttons),
                    html.Div(id='capture-status', style={'fontSize': '12px', 'marginTop': '6px',
                                                         'wordBreak': 'break-all'}),
                ], style={'flex': '1', 'minWidth': '0', 'padding': '0 10px'}),
            ], style={'display': 'flex', 'alignItems': 'flex-start', 'marginTop': '6px'}),
            dcc.Interval(id='stream-interval', interval=STREAM_INTERVAL_MS, n_intervals=0),
            dcc.Interval(id='battery-interval', interval=1000, n_intervals=0),
            html.Div(id='hidden-div', style={'display': 'none'})
        ])

        self.app.callback(
            [dash.dependencies.Output('live-image', 'src'),
             dash.dependencies.Output('stream-info', 'children')],
            [dash.dependencies.Input('stream-interval', 'n_intervals')]
        )(self.update_image)

        self.app.callback(
            [dash.dependencies.Output('pi-battery-gauge', 'value'),
             dash.dependencies.Output('pi-battery-text', 'children')],
            [dash.dependencies.Input('battery-interval', 'n_intervals')]
        )(self.update_battery)

        self.app.callback(
            [dash.dependencies.Output('capture-status', 'children'),
             dash.dependencies.Output('capture-thumb', 'src')],
            [dash.dependencies.Input(f"capture-{key}", 'n_clicks') for key, _, _ in CAPTURE_SETTINGS],
            [dash.dependencies.State('capture-name', 'value'),
             dash.dependencies.State('capture-folder', 'value'),
             dash.dependencies.State('capture-format', 'value')],
            prevent_initial_call=True
        )(self.capture)

        self.app.callback(
            dash.dependencies.Output('hidden-div', 'children'),
            [dash.dependencies.Input('close-button', 'n_clicks')]
        )(self.close_button_clicked)

    # ------------------------------------------------------------ callbacks
    def update_image(self, _):
        if self.closing_event.is_set():
            raise dash.exceptions.PreventUpdate
        with self.camera_lock:
            frame = self.picam2.capture_array()
        now = time.time()
        dt = now - self.last_frame_time
        self.last_frame_time = now
        if dt > 0:
            self.fps = 0.8 * self.fps + 0.2 / dt          # smoothed frames per second
        ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, STREAM_JPEG_QUALITY])
        if not ret:
            return dash.no_update, dash.no_update
        src = "data:image/jpeg;base64," + base64.b64encode(buffer).decode('utf-8')
        info = (f"Stream {frame.shape[1]} x {frame.shape[0]}, JPEG quality {STREAM_JPEG_QUALITY}, "
                f"{len(buffer) / 1024:.0f} kB/frame, {self.fps:.1f} fps")
        return src, info

    def update_battery(self, _):
        pi = self.pi_battery.latest
        return pi["percent"] or 0, battery_text(pi["voltage"], pi["percent"], pi["external_power"])

    def capture(self, *args):
        """Take one still at the resolution of the button that was pressed and save it."""
        name, folder, fmt = args[-3:]
        trigger = dash.callback_context.triggered[0]['prop_id'].split('.')[0]   # e.g. "capture-full"
        key = trigger.replace("capture-", "")
        setting = {k: (text, size) for k, text, size in CAPTURE_SETTINGS}.get(key)
        if setting is None:
            raise dash.exceptions.PreventUpdate
        size = setting[1]

        # File name: only letters, digits, - and _ ; plus date and time so nothing is overwritten
        safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', (name or DEFAULT_NAME).strip()) or DEFAULT_NAME
        folder = os.path.expanduser((folder or DEFAULT_FOLDER).strip())
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            return html.Span(f"Cannot use folder {folder}: {e}", style={'color': '#d62728'}), dash.no_update
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(folder, f"{safe_name}_{stamp}.{fmt}")

        # Switch to a still configuration, take the picture, and return to the stream
        t0 = time.time()
        still_config = self.picam2.create_still_configuration(main={"format": "RGB888", "size": tuple(size)})
        with self.camera_lock:
            frame = self.picam2.switch_mode_and_capture_array(still_config)
        params = [cv2.IMWRITE_JPEG_QUALITY, CAPTURE_JPEG_QUALITY] if fmt == 'jpg' else []
        if not cv2.imwrite(path, frame, params):
            return html.Span(f"Could not write {path}", style={'color': '#d62728'}), dash.no_update
        took = time.time() - t0

        # Small preview of what was saved
        thumb = cv2.resize(frame, (768, int(768 * frame.shape[0] / frame.shape[1])))
        ok, tbuf = cv2.imencode('.jpg', thumb, [cv2.IMWRITE_JPEG_QUALITY, 80])
        thumb_src = "data:image/jpeg;base64," + base64.b64encode(tbuf).decode('utf-8') if ok else dash.no_update
        status = html.Div([
            html.B("Saved: "), path, html.Br(),
            f"{frame.shape[1]} x {frame.shape[0]}, {os.path.getsize(path) / 1e6:.1f} MB, {took:.1f} s",
        ], style={'color': '#2ca02c'})
        return status, thumb_src

    # ------------------------------------------------------------ closing
    def close(self):
        self.closing_event.set()
        self.pi_battery.stop()
        with self.camera_lock:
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
    camera_app = CameraApp(external_stylesheets)
    try:
        camera_app.start()
    except KeyboardInterrupt:
        print("Ctrl+C detected, stopping the application.")
        camera_app.close()


if __name__ == "__main__":
    main()
