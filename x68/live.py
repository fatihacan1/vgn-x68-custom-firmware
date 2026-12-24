"""Live screen: clock, music, notifications, Dispatch and PC status on the X68 LCD.

    python -m x68.live            run until closed (pythonw: no window)
    python -m x68.live --check    show what each source returns, no keyboard access

Fn + O / Fn + P on the keyboard goes to the previous / next page. Needs Lavender Quest 0.12.0
over USB. Nothing is written to flash and nothing leaves this computer.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

FROZEN = getattr(sys, 'frozen', False)
ROOT = Path.home() / 'AppData/Local/VGN X68 Custom Firmware' if FROZEN else Path(__file__).resolve().parents[1]
RUN_KEY, RUN_NAME = r'Software\Microsoft\Windows\CurrentVersion\Run', 'X68 Live Screen'
CONFIG = ROOT / 'live-screen.json'
DEFAULTS = {'notifications': True, 'notification_text': True, 'hide_apps': [], 'twelve_hour': False, 'language': 'en', 'screen_off_in_sleep': True,
            'screens': [{'template': name} for name in ('music', 'dispatch', 'system', 'gif')], 'temperature_url': 'http://127.0.0.1:8085/data.json',
            'gif_folder': str(ROOT / 'gifs'), 'dispatch_folders': [str(Path.home() / 'Dispatch Chats' / '*')]}
_mutex = None


def claim() -> bool:
    """One owner at a time: the live screen or a firmware install, never both."""
    global _mutex
    if sys.platform != 'win32' or _mutex:
        return not _mutex
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, 'Local\\x68-keyboard-owner')
    if not handle or ctypes.get_last_error() == 183:  # already exists
        if handle:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        return False
    _mutex = handle
    return True


def unclaim():
    global _mutex
    if _mutex:
        import ctypes
        ctypes.WinDLL('kernel32').CloseHandle(ctypes.c_void_p(_mutex))
        _mutex = None


def _event(create=False):
    import ctypes
    kernel = ctypes.WinDLL('kernel32'); name = 'Local\\x68-live-screen-stop'
    kernel.CreateEventW.restype = kernel.OpenEventW.restype = ctypes.c_void_p
    handle = kernel.CreateEventW(None, True, False, name) if create else kernel.OpenEventW(0x100002, False, name)
    return kernel, ctypes.c_void_p(handle) if handle else None


def running() -> bool:
    if sys.platform != 'win32':
        return False
    kernel, handle = _event()
    if handle:
        kernel.CloseHandle(handle)
    return bool(handle)


def stop_running(wait=8) -> bool:
    """Ask a running live screen to close; True once none is running."""
    if not running():
        return True
    kernel, handle = _event()
    if handle:
        kernel.SetEvent(handle); kernel.CloseHandle(handle)
    deadline = time.monotonic() + wait
    while running() and time.monotonic() < deadline:
        time.sleep(.1)
    return not running()


def command() -> list[str]:
    if FROZEN:
        return [sys.executable, '--live']
    windowless = Path(sys.executable).with_name('pythonw.exe')
    return [str(windowless if windowless.exists() else sys.executable), str(ROOT / 'app.py'), '--live']


def launch():
    import subprocess
    if not running():
        subprocess.Popen(command(), cwd=str(ROOT), close_fds=True, creationflags=0x208)  # detached, own group


def starts_with_windows() -> bool:
    if sys.platform != 'win32':
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_NAME)
        return True
    except FileNotFoundError:
        return False


def start_with_windows(enable):
    import subprocess, winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enable:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
        elif starts_with_windows():
            winreg.DeleteValue(key, RUN_NAME)


def config() -> dict:
    try:
        return {**DEFAULTS, **json.loads(CONFIG.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_config(**changes):
    """Merge changes into live-screen.json; a running live screen picks them up within a second."""
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        saved = json.loads(CONFIG.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    part = CONFIG.with_suffix('.part'); part.write_text(json.dumps({**saved, **changes}, ensure_ascii=False, indent=2), encoding='utf-8'); part.replace(CONFIG)


def remember_song(song):
    """Keep the last song on this PC, so that Save to keyboard can store it for use without the computer."""
    ROOT.mkdir(parents=True, exist_ok=True)
    picture = ROOT / 'last-song.png'
    if song.art:
        song.art.save(picture)
    else:
        picture.unlink(missing_ok=True)
    (ROOT / 'last-song.json').write_text(json.dumps({'title': song.title, 'artist': song.artist, 'length': song.length}, ensure_ascii=False), encoding='utf-8')


def last_song():
    from PIL import Image
    from .pages import Music
    try:
        saved = json.loads((ROOT / 'last-song.json').read_text(encoding='utf-8'))
        song = Music(str(saved['title']), str(saved['artist']), length=float(saved['length']))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        with Image.open(ROOT / 'last-song.png') as art:
            song.art = art.convert('RGB')
    except (OSError, ValueError):
        pass
    return song


STATE_KEYS = ('cpu', 'ram', 'ram_used', 'ram_total', 'cpu_temp', 'gpu', 'gpu_temp', 'down', 'up')


def remember_state(sources):
    """Keep the last chats and PC numbers on this PC, for Save to keyboard."""
    ROOT.mkdir(parents=True, exist_ok=True)
    kept = {'chats': [[c.name, c.context, c.agents] for c in sources.chats[:3]], 'usage': list(sources.usage), 'history': [round(v) for v in sources.history],
            **{key: sources.system.get(key) for key in STATE_KEYS}}
    part = ROOT / 'last-state.part'; part.write_text(json.dumps(kept, ensure_ascii=False), encoding='utf-8'); part.replace(ROOT / 'last-state.json')


def last_state():
    from .pages import Chat
    try:
        kept = json.loads((ROOT / 'last-state.json').read_text(encoding='utf-8'))
        out = {key: None if kept[key] is None else float(kept[key]) for key in STATE_KEYS}
        out['chats'] = [Chat(str(name), False, context, agents) for name, context, agents in kept['chats']]
        out['usage'] = tuple(float(v) for v in kept['usage'][:2]) if len(kept['usage']) >= 2 else ()
        out['history'] = [float(v) for v in kept['history']]
        return out
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cpu_temperature(tree) -> float | None:
    """CPU temperature in Celsius from LibreHardwareMonitor's data.json."""
    found = {}

    def walk(node, cpu):
        cpu = cpu or 'cpu' in str(node.get('ImageURL', '')).lower()
        if cpu and '/temperature/' in str(node.get('SensorId', '')):
            try:
                value = float(str(node.get('Value', '')).split()[0].replace(',', '.'))
            except (IndexError, ValueError):
                value = 0
            if 0 < value < 130:
                found.setdefault(node.get('Text', ''), value)
        for child in node.get('Children') or ():
            walk(child, cpu)
    walk(tree, False)
    for name in ('Core (Tctl/Tdie)', 'Core (Tctl)', 'CPU Package'):
        if name in found:
            return found[name]
    return next(iter(found.values()), None)


def tail(path: Path, size=16384) -> list[dict]:
    with path.open('rb') as stream:
        stream.seek(0, 2); stream.seek(max(0, stream.tell() - size))
        lines = stream.read().split(b'\n')
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def read_dispatch(patterns, now=None):
    """Chats of the last day, newest first, and the (5 hour, 7 day) usage."""
    import glob
    from .pages import Chat
    now = now or time.time()
    found, usage, newest = [], (), 0
    for pattern in patterns:
        for folder in glob.glob(str(Path(pattern) / '.dispatch')):
            folder = Path(folder)
            try:
                log = folder / 'log.jsonl'; changed = log.stat().st_mtime
                last = next((e for e in reversed(tail(log, 262144)) if 'you' in (e.get('from'), e.get('to'))), {})
                agents = json.loads((folder / 'agents.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            status, touched = {}, 0
            try:
                touched = (folder / 'status' / 'boss.json').stat().st_mtime
                status = json.loads((folder / 'status' / 'boss.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
            if now - max(changed, touched) > 86400:
                continue
            limits = status.get('rate_limits') or {}
            if touched > newest and limits.get('five_hour'):
                newest = touched
                usage = tuple((limits.get(k) or {}).get('used_percentage') or 0 for k in ('five_hour', 'seven_day'))
            working = last.get('from') == 'you' and now - max(changed, touched) < 1200
            found.append((max(changed, touched), Chat(status.get('session_name') or folder.parent.name, working,
                          (status.get('context_window') or {}).get('used_percentage'), len(agents))))
    return [chat for _, chat in sorted(found, key=lambda item: -item[0])], usage


class Sources(threading.Thread):
    """Collects everything in the background. A failing source never stops the others."""

    def __init__(self, settings):
        super().__init__(daemon=True)
        from .pages import Music
        self.settings = settings; self.errors = {}
        self.music = Music(); self.music_read = 0.0; self.music_key = None; self.remembered = None; self.keep_at = time.monotonic() + 5
        self.notices = deque(maxlen=8); self.unread = 0; self.seen = None
        self.chats, self.usage = [], ()
        self.system = {'cpu': 0, 'ram': 0, 'ram_used': 0, 'ram_total': 0, 'cpu_temp': None, 'gpu': None, 'gpu_temp': None, 'down': 0, 'up': 0}
        self.history = deque(maxlen=150); self.net = None; self.nvml = None
        self.ready = threading.Event()

    def run(self):
        asyncio.run(self.loop())

    async def loop(self):
        jobs = [(self.read_music, 1), (self.read_system, 2), (self.read_temperature, 2), (self.read_chats, 2)]
        if self.settings['notifications']:
            jobs.append((self.read_notices, 1.5))
        due = [0.0] * len(jobs)
        while True:
            for i, (job, every) in enumerate(jobs):
                if time.monotonic() >= due[i]:
                    try:
                        await job(); self.errors.pop(job.__name__, None)
                    except Exception as error:  # source unavailable: page shows its empty state
                        self.errors[job.__name__] = repr(error)
                        every = 10
                    due[i] = time.monotonic() + every
            if self.system['ram_total'] and time.monotonic() >= self.keep_at:
                self.keep_at = time.monotonic() + 30
                try:
                    remember_state(self); self.errors.pop('remember_state', None)
                except OSError as error:
                    self.errors['remember_state'] = repr(error)
            self.ready.set()
            await asyncio.sleep(.2)

    async def read_music(self):
        from PIL import Image
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        from winrt.windows.storage.streams import DataReader
        from .pages import Music
        session = (await Manager.request_async()).get_current_session()
        if not session:
            self.music, self.music_key = Music(), None
            return
        info = await session.try_get_media_properties_async()
        line = session.get_timeline_properties()
        playing = int(session.get_playback_info().playback_status) == 4
        position = line.position.total_seconds()
        if playing:  # Players report the position only now and then.
            position += max(0, min(3600, (datetime.now(timezone.utc) - line.last_updated_time).total_seconds()))
        length = line.end_time.total_seconds()
        key = (info.title, info.artist)
        art = self.music.art if key == self.music_key else None
        if art is None and info.thumbnail:
            stream = await info.thumbnail.open_read_async()
            if 0 < stream.size < 16 << 20:
                reader = DataReader(stream.get_input_stream_at(0)); await reader.load_async(stream.size)
                data = bytearray(stream.size); reader.read_bytes(data)
                art = Image.open(io.BytesIO(data)).convert('RGB')
                side = min(art.size)  # square crop: video thumbnails are wide
                left, top = (art.width - side) // 2, (art.height - side) // 2
                art = art.crop((left, top, left + side, top + side)).resize((128, 128))
        self.music_key = key
        self.music = Music(info.title or '', info.artist or '', playing, min(position, length) if length else position, length, art)
        self.music_read = time.monotonic()
        known = (key, art is not None, length > 0)
        if info.title and known != self.remembered:
            remember_song(self.music); self.remembered = known

    async def read_notices(self):
        from winrt.windows.ui.notifications import NotificationKinds
        from winrt.windows.ui.notifications.management import UserNotificationListener
        from .pages import Notice
        listener = UserNotificationListener.current
        if int(listener.get_access_status()) != 1:
            raise PermissionError('Windows notification access is off')
        found = list(await listener.get_notifications_async(NotificationKinds.TOAST))
        hidden = {name.casefold() for name in self.settings['hide_apps']}
        count, ids = 0, set()
        for item in found:
            ids.add(item.id)
            try:
                app = item.app_info.display_info.display_name
            except Exception:
                app = 'Windows'
            if app.casefold() in hidden:
                continue
            count += 1
            if self.seen is not None and item.id not in self.seen:
                binding = item.notification.visual.get_binding('ToastGeneric')
                lines = [e.text for e in binding.get_text_elements() if e.text] if binding else []
                if not self.settings['notification_text']:
                    lines = []
                self.notices.append(Notice(app, lines[0] if lines else 'Yeni bildirim' if self.settings['language'] == 'tr' else 'New notification', ' '.join(lines[1:])))
        self.seen, self.unread = ids, count

    async def read_system(self):
        import psutil
        memory = psutil.virtual_memory()
        value = dict(self.system, cpu=psutil.cpu_percent(), ram=memory.percent, ram_used=(memory.total - memory.available) / 2**30, ram_total=memory.total / 2**30)
        now, net = time.monotonic(), psutil.net_io_counters()
        if self.net:
            span = max(.1, now - self.net[0])
            value['down'], value['up'] = max(0, net.bytes_recv - self.net[1]) / span, max(0, net.bytes_sent - self.net[2]) / span
        self.net = (now, net.bytes_recv, net.bytes_sent)
        if self.nvml is None:
            try:
                import pynvml
                pynvml.nvmlInit(); self.nvml = (pynvml, pynvml.nvmlDeviceGetHandleByIndex(0))
            except Exception:
                self.nvml = False  # no NVIDIA card: the GPU row is left out
        if self.nvml:
            lib, card = self.nvml
            value['gpu'] = lib.nvmlDeviceGetUtilizationRates(card).gpu
            value['gpu_temp'] = lib.nvmlDeviceGetTemperature(card, lib.NVML_TEMPERATURE_GPU)
        self.system = value; self.history.append(value['cpu'])

    async def read_temperature(self):
        # Windows has no CPU temperature for normal programs. LibreHardwareMonitor's
        # local web server supplies it when that program is running.
        import urllib.request
        self.system = dict(self.system, cpu_temp=None) if 'read_temperature' in self.errors else self.system

        def fetch():
            with urllib.request.urlopen(self.settings['temperature_url'], timeout=2) as reply:
                return cpu_temperature(json.loads(reply.read(4 << 20)))
        value = await asyncio.to_thread(fetch)
        self.system = dict(self.system, cpu_temp=value)

    async def read_chats(self):
        self.chats, self.usage = read_dispatch(self.settings['dispatch_folders'])


class Gifs:
    """Plays one file, or the images in a folder one after another, 30 seconds each."""

    def __init__(self, folder):
        self.folder, self.path, self.frames, self.total = Path(folder), None, [], 0

    def frame(self, now):
        from PIL import Image, ImageOps, ImageSequence
        from .templates import pictures
        files = [self.folder] if self.folder.is_file() else pictures(self.folder)
        if not files:
            self.path = None
            return None
        path = files[int(now // 30) % len(files)]
        if path != self.path:
            self.path, self.frames, self.total = path, [], 0
            try:
                with Image.open(path) as source:
                    for i, part in enumerate(ImageSequence.Iterator(source)):
                        if i == 300:
                            break
                        length = max(.04, part.info.get('duration', 100) / 1000)
                        small = ImageOps.fit(part.convert('RGB'), (160, 96), Image.Resampling.LANCZOS).quantize(48, dither=Image.Dither.NONE).convert('RGB')
                        self.frames.append((self.total, small)); self.total += length
            except (OSError, ValueError):
                self.frames = []
        if not self.frames:
            return None
        at = now % self.total
        return next(image for start, image in reversed(self.frames) if start <= at)


class Composer:
    def __init__(self, sources, settings):
        self.sources, self.settings = sources, settings
        self.notice, self.shown_at = None, 0.0
        self.changed, self.checked = self.stamp(), time.monotonic()
        self.revision = 0  # goes up when the settings change
        self.arrange()

    @staticmethod
    def stamp():
        try:
            return CONFIG.stat().st_mtime_ns
        except OSError:
            return 0

    def arrange(self):
        from .templates import clean
        screens = clean(self.settings['screens'])
        self.names = ['home', *(entry['template'] for entry in screens)]
        self.gifs = [None, *(Gifs(entry.get('file') or self.settings['gif_folder']) if entry['template'] == 'gif' else None for entry in screens)]

    def refresh(self):
        if time.monotonic() - self.checked < 1:
            return
        self.checked = time.monotonic()
        if self.stamp() != self.changed:
            self.changed = self.stamp(); self.settings.update(config()); self.revision += 1; self.arrange()

    def frame(self, mode, mac=False, locked=False):
        from dataclasses import replace
        from .pages import State, draw_page
        self.refresh()
        s, clock = self.sources, time.monotonic()
        if self.notice and clock - self.shown_at > self.notice.hold:
            self.notice = None
        if not self.notice and s.notices:
            self.notice, self.shown_at = s.notices.popleft(), clock
        song = s.music
        if song.playing:
            position = song.position + clock - s.music_read
            song = replace(song, position=min(position, song.length) if song.length else position)
        mode = mode if 0 <= mode < len(self.names) else 0
        name = self.names[mode]
        state = State(datetime.now(), int(clock * 5), mac, locked, self.settings['twelve_hour'], self.settings['language'], music=song, chats=s.chats, usage=s.usage,
                      history=list(s.history), unread=s.unread, gif=self.gifs[mode].frame(clock) if name == 'gif' else None,
                      notice=replace(self.notice, age=clock - self.shown_at) if self.notice else None, **s.system)
        return draw_page(name, state)


def session(composer, stop, log=print):
    """One connection: runs until the keyboard goes away or stop is set."""
    from .canvas import Canvas, from_image
    from .firmware import LIVE_CANVAS_CRCS
    from .protocol import ProtocolError, X68Client
    from .settings import SettingsClient, shared_bus
    client = X68Client()
    crc = client.query_version()['reported_crc']
    if crc not in LIVE_CANVAS_CRCS:
        raise ProtocolError(f'Lavender Quest 0.12.0 is not installed (keyboard reports {crc}).')
    settings = SettingsClient(client, ROOT / 'reports/backups')

    def sync():
        settings.sync_clock_live(crc, hour_format=12 if composer.settings['twelve_hour'] else 24)
    sync(); synced = time.monotonic(); revision = composer.revision
    while not stop.is_set():
        with settings._device(wireless=False, bus=False) as device:
            def exchange(data):
                if device.write(data) != 64:
                    raise ProtocolError('Short write.')
                deadline = time.monotonic() + 1
                while time.monotonic() < deadline:
                    reply = bytes(device.read(64, 100))
                    if len(reply) == 64 and reply[0] == 4 and reply[3:7] == data[3:7] and reply[7] in (data[7], 255):
                        return reply
                raise ProtocolError('No reply from the keyboard.')
            screen = Canvas(exchange)
            with shared_bus(60):
                screen.commit()
            log('Live screen running.')
            while not stop.is_set() and time.monotonic() - synced < 600 and revision == composer.revision:
                started = time.monotonic()
                pixels = from_image(composer.frame(screen.mode, screen.mac, screen.locked))
                with shared_bus(60):  # a long upload by the app: wait, then redraw
                    screen.show(pixels)
                rate = .1 if composer.notice or composer.names[screen.mode % 5] == 'gif' else .2
                stop.wait(max(.01, rate - (time.monotonic() - started)))
            if stop.is_set():
                with shared_bus():
                    screen.release()
        sync(); synced = time.monotonic(); revision = composer.revision


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true'); parser.add_argument('--output', type=Path, help='with --check: write the result to this file'); parser.add_argument('--seconds', type=float, default=0, help='stop after this long')
    args = parser.parse_args(argv)
    settings = config(); sources = Sources(settings); composer = Composer(sources, settings)
    if args.check:
        sources.start(); sources.ready.wait(20); time.sleep(2.5)
        started = time.perf_counter(); [composer.frame(m) for m in range(5)]
        report = json.dumps({'music': bool(sources.music.title), 'cover': bool(sources.music.art), 'playing': sources.music.playing, 'notifications': sources.unread,
                          'chats': len(sources.chats), 'working': sum(c.working for c in sources.chats), 'usage': sources.usage, 'system': sources.system,
                          'errors': sources.errors, 'ms_per_page': round((time.perf_counter() - started) * 200, 1)}, indent=2, default=str)
        args.output.write_text(report, encoding='utf-8') if args.output else print(report)
        return
    if not claim():
        sys.exit('The live screen or a firmware install is already running.')
    ROOT.mkdir(parents=True, exist_ok=True)
    journal = ROOT / 'live-screen.log'  # connection events only, never message contents
    if journal.exists() and journal.stat().st_size > 100000:
        journal.unlink()

    def log(message):
        if sys.stdout:
            print(message)
        with journal.open('a', encoding='utf-8') as stream:
            stream.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n')
    log('Started.')
    Path(settings['gif_folder']).mkdir(parents=True, exist_ok=True)
    kernel, asked = _event(create=True)
    sources.start(); sources.ready.wait(20)
    stop = threading.Event()

    def watch():
        kernel.WaitForSingleObject(asked, 0xFFFFFFFF); stop.set()
    threading.Thread(target=watch, daemon=True).start()
    if args.seconds:
        threading.Timer(args.seconds, stop.set).start()
    try:
        last = None
        while not stop.is_set():
            try:
                session(composer, stop, log)
            except Exception as error:  # unplugged, asleep or busy: wait and reconnect
                if str(error) != last:
                    last = str(error); log(last)
                stop.wait(4)
    except KeyboardInterrupt:
        pass  # The keyboard returns to its own clock within 10 seconds.
    finally:
        log('Stopped on request.' if stop.is_set() else 'Ended.')
        unclaim()
        kernel.CloseHandle(asked)


if __name__ == '__main__':
    main()
