"""Screen templates: what each of the (up to five) keyboard screens shows, with and without the computer.

Screen 1 is always the clock scene; the keyboard draws it by itself. Screens 2-5 take any
template. With the computer they are live pages (x68/pages.py). For use without it, every
template also has two frames or more that are stored in the keyboard's own memory: eight in
total for the four screens. Music, Dispatch and PC
status keep their design there and show the last song, chats and numbers from this PC.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from . import pages
from .media import MAX_FRAMES, PreparedMedia, convert_media
from .pages import DIM, GOLD, INK, LILAC, MINT, NIGHT, PANEL, PINK, text

SLOTS = 4  # screens 2-5
NAMES = {'home': 'Clock', 'music': 'Music', 'cassette': 'Cassette', 'dispatch': 'Dispatch', 'system': 'PC status', 'gif': 'Picture / GIF', 'nap': 'Bunny nap', 'resting': 'Resting PC'}
DEFAULT_SCREENS = [{'template': name} for name in ('music', 'dispatch', 'system', 'gif')]
SUFFIXES = ('.gif', '.png', '.jpg', '.jpeg', '.webp', '.bmp')


def clean(screens) -> list[dict]:
    """Up to four valid entries, whatever the settings file holds. A shorter list means removed screens."""
    screens = screens[:SLOTS] if isinstance(screens, list) else DEFAULT_SCREENS
    out = []
    for i, entry in enumerate(screens):
        entry = entry if isinstance(entry, dict) else {}
        name = entry.get('template') if entry.get('template') in NAMES else DEFAULT_SCREENS[i]['template']
        out.append({'template': name, **({'file': str(entry['file'])} if name == 'gif' and entry.get('file') else {})})
    return out


def pictures(folder) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.glob('*') if p.suffix.lower() in SUFFIXES) if folder.is_dir() else []


def demo_cover():
    """An original little album cover for the preview."""
    image, draw = pages.canvas('#7a3f8f'); draw.ellipse((40, 14, 104, 78), fill='#ffb36b'); draw.rectangle((0, 58, 160, 96), fill='#38255c')
    for i in range(4):
        draw.rectangle((0, 62 + i * 8, 160, 63 + i * 8), fill='#e56fb8')
    return image.crop((32, 0, 128, 96)).resize((128, 128), Image.Resampling.NEAREST)


def preview(name, language='en', twelve=False, picture=None, now=None, song=None) -> Image.Image:
    """The live page with sample data (and the last song, when there is one)."""
    state = pages.State(now or datetime.now().replace(second=30), 30, twelve=twelve, language=language, cpu=23, ram=41, ram_used=13.1, ram_total=31.9, cpu_temp=54,
                        gpu=37, gpu_temp=48, down=790000, up=17000, history=[20, 30, 25, 60, 40, 35, 50] * 22, gif=picture if picture or name != 'gif' else _stars(1),
                        music=_song(song) if name == 'music' else pages.Music(),
                        chats=[pages.Chat('My project', True, 42, 2), pages.Chat('Website', False, 18, 1)], usage=(17, 67))
    return pages.draw_page(name, state)


def _song(song):
    if not song or not song.title:
        return pages.Music('Night Drive', 'Demo Band', True, 74, 201, demo_cover())
    return pages.Music(song.title, song.artist, True, song.length * .37, song.length, song.art)


def _player(step, song):
    """Music: the same page as with the computer, holding the last song."""
    return pages.music(pages.State(datetime(2026, 1, 1, 12), step, music=_song(song)))


def _last(name, step, saved, language):
    """Dispatch and PC status: the live page with what was last seen on this PC, marked offline."""
    known = dict(saved or {})
    if not saved:
        known = {'chats': [pages.Chat('My project', False, 42, 2), pages.Chat('Website', False, 18, 1)], 'usage': (17, 67), 'cpu': 23, 'ram': 41, 'ram_used': 13.1, 'ram_total': 31.9,
                 'gpu': 37, 'gpu_temp': 48, 'down': 790000, 'up': 17000, 'history': [20, 30, 25, 60, 40, 35, 50] * 22}
    known['chats'] = [pages.Chat(c.name, False, c.context, c.agents) for c in known.get('chats', [])]  # nothing works while the PC is away
    return pages.draw_page(name, pages.State(datetime(2026, 1, 1, 12), step, language=language, offline=True, **known))


def _tape(step):
    """A cassette with turning reels."""
    image, draw = pages.canvas('#3a2560')
    for y in range(0, 96, 8):
        draw.line((0, y, 159, y), fill='#432b6e')
    draw.rectangle((26, 12, 133, 83), fill=NIGHT); draw.rectangle((28, 14, 131, 81), fill='#e8d9ff'); draw.rectangle((30, 16, 129, 79), fill='#5b4391')
    draw.rectangle((36, 20, 123, 36), fill='#fff1fc'); draw.rectangle((36, 33, 123, 34), fill=PINK); text(draw, (80, 31), 'MIX TAPE 68', 'body', '#3a2560', 'ms')
    draw.rectangle((44, 42, 115, 62), fill=NIGHT)
    for cx in (56, 103):
        draw.ellipse((cx - 8, 44, cx + 8, 60), fill='#e8d9ff'); draw.ellipse((cx - 3, 49, cx + 3, 55), fill=NIGHT)
        for dx, dy in (((0, -6), (0, 6), (-6, 0), (6, 0)) if step else ((-4, -4), (4, 4), (-4, 4), (4, -4))):
            draw.rectangle((cx + dx - 1, 52 + dy - 1, cx + dx, 52 + dy), fill='#8a63c4')
    draw.rectangle((69, 46, 90, 58), fill='#c9793f')
    draw.polygon([(48, 79), (53, 68), (106, 68), (111, 79)], fill='#e8d9ff')
    for x in (62, 79, 96):
        draw.rectangle((x, 73, x + 2, 75), fill=NIGHT)
    for i, height in enumerate((5, 11, 7) if step else (10, 5, 12)):
        draw.rectangle((8 + i * 5, 50 - height, 10 + i * 5, 50), fill=GOLD); draw.rectangle((139 + i * 5, 50 - height, 141 + i * 5, 50), fill=GOLD)
    return image


def _desk(step):
    """The bunny naps next to a terminal."""
    image, draw = pages.canvas()
    for i in range(18):
        draw.point(((i * 53 + 11) % 160, (i * 29 + 5) % 60), fill=INK if (i + step) % 3 else DIM)
    draw.rectangle((0, 74, 159, 95), fill='#4d3a78'); draw.line((0, 74, 159, 74), fill=LILAC)
    draw.rectangle((22, 20, 93, 67), fill=LILAC); draw.rectangle((25, 23, 90, 64), fill='#0f0b1c'); draw.rectangle((50, 68, 65, 73), fill='#8f78c4')
    text(draw, (30, 36), 'DISPATCH', 'body', MINT, 'ls')
    text(draw, (30, 48), 'all agents rest', 'small', DIM, 'ls'); text(draw, (30, 60), '>', 'small', GOLD, 'ls')
    if step:
        draw.rectangle((36, 53, 40, 60), fill=GOLD)
    pages.bunny(draw, 112, 60, 0, True)
    text(draw, (128, 56 - 2 * step), 'z', 'small', INK, 'ls'); text(draw, (134, 48 - 2 * step), 'z', 'body', DIM, 'ls')
    return image


def _rest(step):
    """The PC has gone to sleep."""
    image, draw = pages.canvas('#1d2747')
    for y in range(0, 96, 6):
        draw.line((0, y, 159, y), fill='#212c50')
    draw.rectangle((36, 10, 123, 65), fill='#d6def5'); draw.rectangle((40, 14, 119, 59), fill='#101a33')
    draw.rectangle((72, 66, 87, 73), fill='#9aa8cf'); draw.rectangle((56, 74, 103, 77), fill='#d6def5')
    for y in range(-9, 10):
        for x in range(-9, 10):
            if x * x + y * y <= 81 and (x - 4) ** 2 + (y + 3) ** 2 > 64:
                draw.point((66 + x, 36 + y), fill=GOLD)
    text(draw, (82, 42 - step), 'z', 'body', INK, 'ls'); text(draw, (91, 34 - step), 'z', 'title', INK, 'ls')
    draw.rectangle((116, 62, 118, 63), fill=GOLD if step else '#6d5a3c')
    text(draw, (80, 92), 'PC is resting', 'body', INK, 'ms', '#101a33')
    return image


def _stars(step):
    """Picture / GIF without a file: the night walk."""
    now = datetime(2026, 1, 1, 22)
    image, draw = pages.canvas(); pages.scene(draw, now, step * 3); pages.bunny(draw, 70 + step * 3, 66, 1 + step * 2)
    return image


ART = {'music': (_player, 350), 'cassette': (_tape, 350), 'dispatch': (None, 900), 'system': (None, 900), 'nap': (_desk, 800), 'resting': (_rest, 900), 'gif': (_stars, 500)}


def stored(screens, folder, song=None, saved=None, language='en') -> list[PreparedMedia | None]:
    """What goes into the keyboard's memory for screens 2-5. None = the clock scene."""
    screens = clean(screens)
    files, waiting = {}, pictures(folder)
    for i, entry in enumerate(screens):
        if entry['template'] == 'gif':
            chosen = Path(entry['file']) if entry.get('file') else waiting.pop(0) if waiting else None
            if chosen and chosen.is_file():
                files[i] = chosen
    drawn = [i for i, entry in enumerate(screens) if entry['template'] in ART and i not in files]
    room = MAX_FRAMES - 2 * len(drawn)  # pictures and GIFs share what the drawn templates leave
    out = [None] * SLOTS
    for i in drawn:
        paint, period = ART[screens[i]['template']]
        frames = [_last(screens[i]['template'], n, saved, language) if paint is None else paint(n, song) if paint is _player else paint(n) for n in (0, 1)]
        out[i] = PreparedMedia('template:' + screens[i]['template'], frames, period, 2, period * 2, 'Crop')
    for n, (i, path) in enumerate(files.items()):
        share = room // (len(files) - n)
        out[i] = convert_media(path, 'Crop', max_frames=share); room -= len(out[i].frames)
    return out
