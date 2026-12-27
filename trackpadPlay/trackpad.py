
import ctypes
import plistlib
import time
import re
import json
import websocket

# ==========================================
# WebSocket Configuration
# ==========================================

WS_URL = "ws://192.168.0.60:8765"

DURATION = 0.1
LEVEL = 1.0
SEGMENT_MS = 3.0

# ==========================================
# CoreFoundation and MultitouchSupport
# ==========================================

cf = ctypes.CDLL(
    "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
)

mt = ctypes.CDLL(
    "/System/Library/PrivateFrameworks/MultitouchSupport.framework/MultitouchSupport"
)

cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
cf.CFArrayGetCount.restype = ctypes.c_long

cf.CFArrayGetValueAtIndex.argtypes = [
    ctypes.c_void_p, ctypes.c_long
]
cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p

cf.CFDataCreate.argtypes = [
    ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long
]
cf.CFDataCreate.restype = ctypes.c_void_p

cf.CFPropertyListCreateWithData.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.c_void_p,
]
cf.CFPropertyListCreateWithData.restype = ctypes.c_void_p

cf.CFRelease.argtypes = [ctypes.c_void_p]
cf.CFRelease.restype = None

mt.MTDeviceCreateList.argtypes = []
mt.MTDeviceCreateList.restype = ctypes.c_void_p

mt.MTDeviceGetDeviceID.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint64),
]
mt.MTDeviceGetDeviceID.restype = ctypes.c_int32

has_is_builtin = hasattr(mt, "MTDeviceIsBuiltIn")

if has_is_builtin:
    mt.MTDeviceIsBuiltIn.argtypes = [ctypes.c_void_p]
    mt.MTDeviceIsBuiltIn.restype = ctypes.c_bool

mt.MTActuatorCreateFromDeviceID.argtypes = [ctypes.c_uint64]
mt.MTActuatorCreateFromDeviceID.restype = ctypes.c_void_p

mt.MTActuatorOpen.argtypes = [ctypes.c_void_p]
mt.MTActuatorOpen.restype = ctypes.c_int32

mt.MTActuatorClose.argtypes = [ctypes.c_void_p]
mt.MTActuatorClose.restype = ctypes.c_int32

mt.MTActuationCreateFromDictionary.argtypes = [
    ctypes.c_void_p, ctypes.c_int32
]
mt.MTActuationCreateFromDictionary.restype = ctypes.c_void_p

mt.MTActuationActuate.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_float,
    ctypes.c_float,
]
mt.MTActuationActuate.restype = ctypes.c_int32


# ==========================================
# CoreFoundation Helpers
# ==========================================

def dict_to_cf(py_dict: dict) -> int:
    raw = plistlib.dumps(py_dict, fmt=plistlib.FMT_BINARY)

    cf_data = cf.CFDataCreate(None, raw, len(raw))

    if not cf_data:
        raise RuntimeError("CFDataCreate failed")

    try:
        cf_dict = cf.CFPropertyListCreateWithData(
            None, cf_data, 0, None, None
        )

        if not cf_dict:
            raise RuntimeError(
                "CFPropertyListCreateWithData failed"
            )

        return cf_dict

    finally:
        cf.CFRelease(cf_data)


def wait_until(target_time: float):
    margin = 0.0015

    while True:
        remaining = target_time - time.perf_counter()

        if remaining <= 0:
            return

        if remaining > margin:
            time.sleep(remaining - margin)


# ==========================================
# Haptic Trackpad
# ==========================================

class HapticTrackpad:
    def __init__(self, prefer_external: bool = False):
        self.actuator = None
        dev_list = mt.MTDeviceCreateList()

        if not dev_list:
            raise RuntimeError("No trackpads found.")

        devices = []

        try:
            count = cf.CFArrayGetCount(dev_list)
            for i in range(count):
                dev = cf.CFArrayGetValueAtIndex(dev_list, i)
                dev_id = ctypes.c_uint64(0)
                if mt.MTDeviceGetDeviceID(dev, ctypes.byref(dev_id)) == 0:
                    builtin = (
                        bool(mt.MTDeviceIsBuiltIn(dev))
                        if has_is_builtin else True
                    )
                    devices.append((dev_id.value, builtin))

        finally:
            cf.CFRelease(dev_list)

        if not devices:
            raise RuntimeError("Could not identify trackpad.")

        devices.sort(
            key=lambda d: d[1],
            reverse=not prefer_external
        )

        for dev_id, _ in devices:
            act_ref = mt.MTActuatorCreateFromDeviceID(dev_id)
            if act_ref:
                if mt.MTActuatorOpen(act_ref) == 0:
                    self.actuator = act_ref
                    return
                cf.CFRelease(act_ref)
                
        raise RuntimeError("Could not open Force Touch actuator.")

    def close(self):
        if getattr(self, "actuator", None):
            mt.MTActuatorClose(self.actuator)
            cf.CFRelease(self.actuator)
            self.actuator = None

    def __del__(self):
        self.close()

    def play(
        self,
        tones: list[tuple[float, float]],
        ms: float = 20.0,
        level: float = 1.0
    ):
        if not self.actuator or not tones:
            return

        total_amp = max(
            sum(amp for _, amp in tones),
            0.0001
        )

        level = max(0.0, min(1.0, float(level)))
        ms_float = float(ms)

        shape = {
            "BaseWaveform": {
                "Type": "Gaussian",
                "Amplitude": 0.0,
                "DurationMS": ms_float,
            },
            "Tones": [
                {
                    "Type": "Sine",
                    "Amplitude": float(amp / total_amp),
                    "DurationMS": ms_float,
                    "DelayMS": 0.0,
                    "FrequencykHz": float(hz / 1000.0),
                }
                for hz, amp in tones
            ],
        }

        cf_shape = dict_to_cf(shape)

        try:
            actuation = mt.MTActuationCreateFromDictionary(
                cf_shape, 0
            )
        finally:
            cf.CFRelease(cf_shape)

        if actuation:
            try:
                mt.MTActuationActuate(
                    actuation,
                    self.actuator,
                    0,
                    ctypes.c_float(level),
                    ctypes.c_float(0.0),
                )
            finally:
                cf.CFRelease(actuation)

    def play_tone(
        self,
        freq_hz: float,
        duration_sec: float,
        level: float = 1.0,
        segment_ms: float = 20.0
    ):
        self.play_chord(
            [(freq_hz, 1.0)],
            duration_sec,
            level=level,
            segment_ms=segment_ms
        )

    def play_chord(
        self,
        tones: list[tuple[float, float]],
        duration_sec: float,
        level: float = 1.0,
        segment_ms: float = 20.0
    ):
        end_time = time.perf_counter() + duration_sec
        next_tick = time.perf_counter()
        seg_sec = segment_ms / 1000.0

        while True:
            remaining = end_time - next_tick

            if remaining <= 0.002:
                break

            chunk_ms = min(segment_ms, remaining * 1000.0)

            self.play(
                tones,
                ms=chunk_ms,
                level=level
            )

            next_tick += min(seg_sec, remaining)
            wait_until(next_tick)


# ==========================================
# Frequency Parser
# ==========================================

def extract_frequency(message):

    try:
        data = json.loads(message)

        if isinstance(data, dict) and "hz" in data:
            return float(data["hz"])

    except (ValueError, TypeError):
        pass

    match = re.search(
        r'(\d+(?:\.\d+)?)\s*Hz\b',
        str(message),
        re.IGNORECASE
    )

    if match:
        return float(match.group(1))

    return None


# ==========================================
# WebSocket Client
# ==========================================

class HapticWebSocket:
    def __init__(self, trackpad):
        self.trackpad = trackpad

    def on_open(self, ws):
        print("[WS] Connected!")

    def on_message(self, ws, message):
        print("[WS] Received:", message)
        freq = extract_frequency(message)
        if freq is not None:
            print(f"[HAPTIC] Playing {freq} Hz")
            self.trackpad.play_tone(
                freq_hz=freq,
                duration_sec=DURATION,
                level=3,
                segment_ms=SEGMENT_MS
            )
        else:
            print("[HAPTIC] No frequency found.")

    def on_error(self, ws, error):
        print("[WS] Error:", error)

    def on_close(self, ws, code, reason):
        print("[WS] Disconnected:", code, reason)

    def start(self):
        ws = websocket.WebSocketApp(
            WS_URL,
            on_open=self.on_open,
            on_message=self.on_message,
            on_error=self.on_error,
            on_close=self.on_close
        )
        ws.run_forever()


# ==========================================
# Main
# ==========================================

if __name__ == "__main__":
    print("[HAPTIC] Initializing trackpad...")
    trackpad = HapticTrackpad()
    print("[HAPTIC] Connecting to:", WS_URL)
    client = HapticWebSocket(trackpad)
    try:
        client.start()
    except KeyboardInterrupt:
        print("\n[HAPTIC] Shutting down...")
    finally:
        trackpad.close()
