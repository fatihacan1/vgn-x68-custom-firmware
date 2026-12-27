import json, os, random, sys, tempfile, time, unittest
from array import array
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from x68 import canvas, firmware, firmware_source, live, pages
from x68.protocol import ProtocolError


class FakeKeyboard:
    def __init__(self): self.px, self.live, self.sent = array('H', bytes(canvas.PIXELS * 2)), 0, []
    def exchange(self, data):
        self.sent.append(data); reply = bytearray(data)
        if data[7] == canvas.COMMIT: reply[8:12] = bytes([2, 0, 255, self.live]); self.live = data[8]
        elif data[7] == canvas.RELEASE: self.live = 0
        elif not self.live: reply[7] = 255
        else: canvas.apply(self.px, data)
        return bytes(reply)


class CanvasTests(unittest.TestCase):
    def test_random_edits_reach_the_same_picture_within_packet_limits(self):
        rng, board = random.Random(3), FakeKeyboard(); screen = canvas.Canvas(board.exchange); px = array('H', bytes(canvas.PIXELS * 2))
        for _ in range(25):
            for _ in range(rng.randrange(1, 40)):
                at, n = rng.randrange(canvas.PIXELS), rng.randrange(1, 300); colours = [rng.randrange(65536) for _ in range(rng.choice((1, 2, 4, 40)))]
                for i in range(at, min(canvas.PIXELS, at + n)): px[i] = rng.choice(colours)
            screen.show(px); self.assertEqual(board.px, px)
        self.assertTrue(all(len(p) == 64 and 1 <= p[4] <= 56 and int.from_bytes(p[1:3], 'little') == sum(p[3:]) & 0xFFFF for p in board.sent))
        self.assertEqual((screen.mode, screen.mac, screen.locked), (2, False, True))

    def test_unchanged_frame_costs_one_packet_and_lost_screen_is_redrawn(self):
        board = FakeKeyboard(); screen = canvas.Canvas(board.exchange); px = array('H', [5]) * canvas.PIXELS
        screen.show(px); self.assertEqual(screen.show(px), 1)
        board.live = 0; board.px[100] = 9; px[0] = 6; board.live = 0
        screen.commit(); screen.show(px); self.assertEqual(board.px, px)

    def test_refused_packet_raises(self):
        with self.assertRaises(ProtocolError): canvas.Canvas(FakeKeyboard().exchange)._send(canvas.packet(0, 0, b'\1\2'))
        for bad in ((0, canvas.PIXELS, b'\1\2'), (0, 0, b''), (0, 0, bytes(57))):
            with self.assertRaises(ProtocolError): canvas.packet(*bad)


class PageTests(unittest.TestCase):
    def test_every_page_draws_full_empty_and_overlong_content_quickly_enough(self):
        art = Image.effect_noise((64, 64), 90).convert('RGB'); long = 'Çok uzun bir başlık ğüşiöç ' * 9
        full = dict(music=pages.Music(long, long, True, 5000, 6000, art), chats=[pages.Chat(long, True, 99)] * 9, usage=(100, 100), cpu=100, ram=100, gpu=100, gpu_temp=101, down=9e9, up=9e9, history=[100] * 400, unread=500, notice=pages.Notice(long, long, long, 3))
        for hour in range(24):
            for name in pages.PAGES:
                for extra in ({}, full):
                    image = pages.draw_page(name, pages.State(datetime(2026, 12, 31, hour, 59, 59), beat=hour * 7, twelve=bool(hour % 2), mac=bool(hour % 3), **extra))
                    self.assertEqual((image.mode, image.size), ('RGB', (160, 96)))
        self.assertLess(len(canvas.encode(canvas.from_image(pages.home(pages.State(datetime(2026, 1, 1, 14)))))), 120)


class SourceTests(unittest.TestCase):
    def test_dispatch_state_comes_from_the_last_message_with_the_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, last, age in (('Working', 'you', 0), ('Done', 'boss', 60), ('Old', 'you', 90000)):
                folder = Path(tmp) / name / '.dispatch'; (folder / 'status').mkdir(parents=True); (folder / 'agents.json').write_text('["boss"]')
                (folder / 'log.jsonl').write_text(json.dumps({'from': last, 'to': 'boss' if last == 'you' else 'you'}) + '\nbroken')
                (folder / 'status/boss.json').write_text(json.dumps({'session_name': name, 'context_window': {'used_percentage': 40}, 'rate_limits': {'five_hour': {'used_percentage': 7 if name == 'Working' else 1}, 'seven_day': {'used_percentage': 9}}}))
                for file in (folder / 'log.jsonl', folder / 'status/boss.json'): os.utime(file, (time.time() - age,) * 2)
            chats, usage = live.read_dispatch([str(Path(tmp) / '*')])
        self.assertEqual([(c.name, c.working, c.context) for c in chats], [('Working', True, 40), ('Done', False, 40)]); self.assertEqual(usage, (7, 9))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_firmware_install_is_refused_while_the_live_screen_runs(self):
        from tools import reflash_v0113
        with patch.object(live, 'claim', return_value=False), patch.object(reflash_v0113, '_reflash') as write:
            with self.assertRaises(RuntimeError): reflash_v0113.reflash(b'')
            write.assert_not_called()


class TemplateTests(unittest.TestCase):
    def test_every_arrangement_fits_the_keyboard_memory(self):
        import itertools
        from x68 import templates
        from x68.media import screen_table
        with tempfile.TemporaryDirectory() as folder:
            for n in range(3):
                frames = [Image.new('RGB', (160, 96), (n * 60, i * 20, 0)) for i in range(10)]
                frames[0].save(Path(folder) / f'{n}.gif', save_all=True, append_images=frames[1:], duration=100)
            for names in itertools.product(('home', 'music', 'dispatch', 'system', 'gif', 'nap'), repeat=4):
                slots = templates.stored([{'template': n} for n in names], folder)
                self.assertLessEqual(sum(len(m.frames) for m in slots if m), 8); self.assertEqual([m is None for m in slots], [n == 'home' for n in names])
                if any(slots): screen_table(slots)

    def test_music_without_the_computer_is_the_live_page_with_the_last_song(self):
        from datetime import datetime
        from x68 import pages, templates
        song = pages.Music('My Song', 'Me', True, 0, 200, Image.new('RGB', (128, 128), '#208040'))
        with tempfile.TemporaryDirectory() as folder, patch.object(live, 'ROOT', Path(folder)):
            self.assertIsNone(live.last_song()); live.remember_song(song); kept = live.last_song()
            self.assertEqual((kept.title, kept.artist, kept.length, kept.art.tobytes()), ('My Song', 'Me', 200, song.art.tobytes()))
            frames = templates.stored([{'template': 'music'}], folder, kept)[0].frames
            page = pages.draw_page('music', pages.State(datetime(2026, 5, 5, 12), 0, music=pages.Music('My Song', 'Me', True, 74, 200, song.art)))
            self.assertEqual(frames[0].tobytes(), page.tobytes()); self.assertNotEqual(frames[0].tobytes(), frames[1].tobytes())
            live.remember_song(pages.Music('No cover', '')); self.assertIsNone(live.last_song().art)

    def test_dispatch_and_pc_status_keep_their_design_and_last_values_offline(self):
        from collections import deque
        from types import SimpleNamespace
        from x68 import pages, templates
        numbers = {'cpu': 20, 'ram': 40, 'ram_used': 13, 'ram_total': 32, 'cpu_temp': None, 'gpu': 30, 'gpu_temp': 50, 'down': 1, 'up': 2}
        source = SimpleNamespace(chats=[pages.Chat('Mine', True, 40, 2)], usage=(10, 20), history=deque([1, 2, 3]), system=numbers)
        with tempfile.TemporaryDirectory() as folder, patch.object(live, 'ROOT', Path(folder)):
            self.assertIsNone(live.last_state()); live.remember_state(source); saved = live.last_state()
            self.assertEqual([(c.name, c.working) for c in saved['chats']], [('Mine', False)]); self.assertEqual({k: saved[k] for k in numbers}, numbers)
            slots = templates.stored([{'template': 'dispatch'}, {'template': 'system'}], folder, None, saved)
            from datetime import datetime
            for slot, name in zip(slots, ('dispatch', 'system')):
                page = pages.draw_page(name, pages.State(datetime.now(), 0, **saved)); below = (0, 17, 160, 96)
                self.assertEqual(slot.frames[0].crop(below).tobytes(), page.crop(below).tobytes()); self.assertNotEqual(slot.frames[0].tobytes(), slot.frames[1].tobytes())
            (Path(folder) / 'last-state.json').write_text('{"chats": 5}'); self.assertIsNone(live.last_state())

    def test_broken_settings_fall_back_to_the_defaults(self):
        from x68 import templates
        for bad in (None, 'x', [1, None, {'template': 'nope'}, {}]): self.assertEqual(templates.clean(bad), templates.DEFAULT_SCREENS)
        self.assertEqual(templates.clean([]), [])  # every extra screen removed
        self.assertEqual(len(templates.clean([{'template': 'gif'}] * 9)), 4)

    def test_keyboard_scene_tables_match_the_app_design(self):
        from tools import make_home_assets
        self.assertEqual(make_home_assets.build(), (Path(__file__).resolve().parents[1] / 'firmware/home_assets.h').read_text(encoding='utf-8'))

    def test_cpu_temperature_prefers_the_package_sensor(self):
        sensor = lambda text, value, kind='temperature': {'Text': text, 'Value': value, 'SensorId': f'/amdcpu/0/{kind}/2', 'ImageURL': 'images/transparent.png'}
        tree = {'Children': [{'ImageURL': 'images_icon/nvidia.png', 'Children': [dict(sensor('GPU Core', '70,0 °C'), SensorId='/gpu-nvidia/0/temperature/0')]},
                             {'ImageURL': 'images_icon/cpu.png', 'Children': [{'Children': [sensor('CCD1 (Tdie)', '50,1 °C'), sensor('Core (Tctl/Tdie)', '54,3 °C'), sensor('CPU Total', '9 %', 'load')]}]}]}
        self.assertEqual(live.cpu_temperature(tree), 54.3); self.assertIsNone(live.cpu_temperature({'Children': []}))


class ScreenKeyTests(unittest.TestCase):
    def client(self):
        from contextlib import contextmanager
        from x68.settings import SettingsClient
        client = SettingsClient(None, None); client.block, client.writes = bytearray(range(64)), []; client.block[45:64] = bytes(19)
        @contextmanager
        def nothing(*a, **k): yield None
        client._device = client._transaction = nothing
        client._read = lambda device, command, size: bytes(client.block)
        def write(device, command, data): client.writes.append(command); client.block[:] = data
        client._write = write; client._backup = lambda *a: 'backup'
        return client

    def test_keys_never_touch_the_stored_screens(self):
        from x68.settings import SCREEN_KEY_CHOICES as KEYS, SCREEN_KEY_DEFAULTS, screen_keys
        client = self.client(); crc = firmware.LIVE_CANVAS_CRC; self.assertEqual(screen_keys(client.block), SCREEN_KEY_DEFAULTS)
        client.block[45:64] = b'XS\1' + bytes(range(1, 17)); before = bytes(client.block)  # a table written for 0.10.0
        self.assertTrue(client.set_screen_options(crc, KEYS['PAGEUP'], KEYS['PAGEDOWN'], True)['changed'])
        self.assertEqual(screen_keys(client.block), (KEYS['PAGEUP'], KEYS['PAGEDOWN'])); self.assertEqual(client.block[46] & 128, 128)
        self.assertEqual([i for i in range(64) if client.block[i] != before[i]], [45, 46, 47])
        self.assertFalse(client.set_screen_options(crc, KEYS['PAGEUP'], KEYS['PAGEDOWN'], True)['changed'])

    def test_removed_screens_are_marked_and_the_sleep_choice_is_kept_apart_from_the_key(self):
        from x68.media import screen_parameters
        from x68.settings import screen_keys
        block = bytearray(64); table = [(0, 2, 350), None, None, None]
        out = screen_parameters(block, table, 1, (41, 42, False, True), count=2)
        self.assertEqual(out[48:64], bytes([0, 2, 94, 1, 0, 0, 0, 0]) + b'\xff\0\0\0' * 2); self.assertEqual(screen_keys(out), (41, 42)); self.assertEqual(out[47] & 128, 128)

    def test_old_garbage_is_not_taken_for_a_table(self):
        from x68.media import screen_options
        block = bytearray(64); block[61:63] = b'\x3e\x3f'  # the keys as 0.11.0 stored them
        self.assertEqual(screen_options(block, 41, 42)[48:64], bytes(16))

    def test_unsafe_choices_write_nothing(self):
        from x68.settings import PHYSICAL_KEY_INDICES as ALL, SCREEN_KEY_CHOICES as KEYS
        client = self.client()
        for args in ((firmware.LIVE_CANVAS_CRC, KEYS['O'], KEYS['O']), (firmware.LIVE_CANVAS_CRC, ALL['A'], KEYS['P']), (firmware.LIVE_CANVAS_CRC, 200, KEYS['P']), ('C95FC12D', KEYS['O'], KEYS['P'])):
            with self.assertRaises(ProtocolError): client.set_screen_options(*args)
        self.assertEqual(client.writes, [])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_two_programs_take_turns_on_the_bus(self):
        import threading
        from x68.settings import shared_bus
        result = []
        def other():
            try:
                with shared_bus(.1): result.append('in')
            except ProtocolError: result.append('busy')
        with shared_bus():
            thread = threading.Thread(target=other); thread.start(); thread.join()
        thread = threading.Thread(target=other); thread.start(); thread.join()
        self.assertEqual(result, ['busy', 'in'])


class BuildTests(unittest.TestCase):
    def test_patch_rebuilds_the_reviewed_image(self):
        cached = Path(__file__).resolve().parents[1] / 'firmware-cache/stock-v0113.bin'
        if not cached.exists(): self.skipTest('Official payload is not cached')
        stock = cached.read_bytes(); image = firmware_source.apply_patch(stock, 'lavender-quest-0.12.0')
        firmware.validate_native_screen(image, stock); self.assertEqual(image[-4:][::-1].hex().upper(), firmware.LIVE_CANVAS_CRC)


if __name__ == '__main__': unittest.main()
