"""LCD pages for the live canvas: pure drawing, 160x96, no device or Windows access.

Each page takes a State and returns a PIL image, so the same code feeds the
keyboard, the previews and the tests.
"""
from __future__ import annotations

import colorsys
import math
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 160, 96
FONTS = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1])) / 'assets' / 'fonts'
INK, DIM, NIGHT, PANEL, LINE = '#fff1fc', '#a997c4', '#171229', '#2a2042', '#6a5590'
MINT, PINK, GOLD, LILAC, RED = '#b7f1db', '#f0a6dc', '#f6d78c', '#d9c4ff', '#ff8d9b'
MONTHS = {'en': 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(), 'tr': 'OCA ŞUB MAR NİS MAY HAZ TEM AĞU EYL EKİ KAS ARA'.split()}
DAYS = {'en': 'MON TUE WED THU FRI SAT SUN'.split(), 'tr': 'PZT SAL ÇAR PER CUM CMT PAZ'.split()}
TURKISH = {'No music playing': 'Müzik çalmıyor', 'Play a song to see it here': 'Bir şarkı aç, burada görünsün', 'No open chats': 'Açık sohbet yok',
           'working': 'çalışıyor', 'ready': 'hazır', '5 h': '5 sa', '7 d': '7 gün', 'MY PC': 'BİLGİSAYAR', 'offline': 'çevrimdışı', 'GIF screen': 'GIF ekranı',
           'Put files in the gifs folder': 'gifs klasörüne dosya at'}


def say(state, english):
    return TURKISH[english] if state.language == 'tr' else english


PAGES = ('home', 'music', 'dispatch', 'system', 'gif')


@dataclass
class Music:
    title: str = ''
    artist: str = ''
    playing: bool = False
    position: float = 0
    length: float = 0
    art: Image.Image | None = None


@dataclass
class Chat:
    name: str
    working: bool = False
    context: float | None = None
    agents: int = 1


@dataclass
class Notice:
    app: str
    title: str
    body: str = ''
    age: float = 0  # seconds since it appeared
    hold: float = 7


@dataclass
class State:
    now: datetime
    beat: int = 0  # animation counter, about 5 per second
    mac: bool = False
    locked: bool = False
    twelve: bool = False
    language: str = 'en'
    battery: int = 0  # standalone scene only; 0 = not shown
    music: Music = field(default_factory=Music)
    chats: list = field(default_factory=list)
    usage: tuple = ()  # (five hour %, seven day %)
    cpu: float = 0
    ram: float = 0
    ram_used: float = 0  # GB
    ram_total: float = 0
    cpu_temp: float | None = None
    gpu: float | None = None
    gpu_temp: float | None = None
    down: float = 0
    up: float = 0
    history: list = field(default_factory=list)
    unread: int = 0
    notice: Notice | None = None
    gif: Image.Image | None = None
    offline: bool = False  # stored in the keyboard: a clock would stand still, so none is shown


@lru_cache(None)
def font(name):
    file, size = {'big': ('Jersey10-Regular', 40), 'title': ('Jersey10-Regular', 20),
                  'body': ('Jersey20-Regular', 16), 'small': ('Micro5-Regular', 11)}[name]
    return ImageFont.truetype(str(FONTS / f'{file}.ttf'), size)


def canvas(colour=NIGHT):
    image = Image.new('RGB', (W, H), colour)
    draw = ImageDraw.Draw(image)
    draw.fontmode = '1'  # crisp pixels, and far fewer bytes to send
    return image, draw


def text(draw, xy, value, kind='body', fill=INK, anchor='la', shadow=None):
    if shadow:
        draw.text((xy[0] + 1, xy[1] + 1), value, font=font(kind), fill=shadow, anchor=anchor)
    draw.text(xy, value, font=font(kind), fill=fill, anchor=anchor)


def width(value, kind='body'):
    return int(font(kind).getlength(value))


@lru_cache(256)
def clip(value, room, kind='body'):
    value = ' '.join(value[:400].split())[:80]  # nothing longer fits 160 pixels
    if width(value, kind) <= room:
        return value
    while value and width(value + '..', kind) > room:
        value = value[:-1]
    return value.rstrip() + '..'


def ticker(image, box, value, kind, fill, beat):
    """Text that scrolls only when it does not fit."""
    x, y, x2, y2 = box
    value = ' '.join(value[:400].split())[:120]
    room, length = x2 - x, width(value, kind)
    layer = Image.new('L', (room, y2 - y), 0)
    draw = ImageDraw.Draw(layer); draw.fontmode = '1'
    if length <= room:
        draw.text((0, 0), value, font=font(kind), fill=255)
    else:
        loop = length + 24
        shift = max(0, beat % (loop // 2 + 12) - 12) * 2  # rest at the start of each lap
        draw.text((-shift, 0), value, font=font(kind), fill=255)
        draw.text((loop - shift, 0), value, font=font(kind), fill=255)
    image.paste(fill, (x, y), layer)


def bar(draw, box, share, fill, back='#3a2d58'):
    x, y, x2, y2 = box
    draw.rectangle(box, fill=back)
    if share > 0:
        draw.rectangle((x, y, x + max(0, round((x2 - x) * min(1, share))), y2), fill=fill)


BUNNY = ('..11....11..', '.1331..1331.', '.1331..1331.', '.1331..1331.', '.1111111111.', '111111111111', '112111111211', '112111111211',
         '141111111141', '.1111551111.', '666666666666', '.7711111177.', '.1111111111.', '.1111111111.')


def bunny(draw, x, y, beat, asleep=False):
    colours = {'1': '#b7f1db', '2': '#2a1d3f', '3': '#f3b6dd', '4': '#f7a8c8', '5': '#ef7fae', '6': '#e56fb8', '7': '#8fd9bd'}
    hop = 0 if asleep else (0, 1, 2, 1)[beat % 4]
    blink = asleep or beat % 24 == 0
    for row, line in enumerate(BUNNY):
        for column, key in enumerate(line):
            if key == '.':
                continue
            if key == '2' and blink:
                key = '2' if row == 7 else '1'
            draw.point((x + column, y + row - hop), fill=colours[key])
    if not asleep:
        flutter = beat % 2
        draw.line((x - 4, y + 10 - hop + flutter, x - 1, y + 10 - hop), fill='#e56fb8')
    for foot in ((x + 2, x + 8) if beat % 2 or asleep else (x + 1, x + 9)):
        draw.rectangle((foot, y + 14 - hop, foot + 1, y + 14 - hop), fill='#8fd9bd')


SKIES = {  # sky bands top to bottom, far hills, near hills, ground, ground edge
    'night': (('#120d28', '#1a1338', '#251a4a', '#34245e'), '#2f2356', '#221843', '#3d2f68', '#8f78c4'),
    'dawn': (('#3b2c6b', '#74498c', '#c06f9b', '#f3a58f'), '#7c4f8f', '#54386f', '#6a4d86', '#ffd0b0'),
    'day': (('#4a6fc9', '#6b93de', '#93b7ec', '#bfd8f5'), '#7f9fd8', '#5f7fbd', '#5b9a86', '#c8f3d5'),
    'dusk': (('#2c1f58', '#5b3179', '#a5488a', '#ea7f86'), '#5c3578', '#3d2559', '#553a78', '#ffb3a1'),
}


def daypart(hour):
    return 'night' if hour < 6 or hour >= 20 else 'dawn' if hour < 9 else 'day' if hour < 17 else 'dusk'


def scene(draw, now, beat, floor=80):
    part = daypart(now.hour)
    bands, far, near, ground, edge = SKIES[part]
    step = floor / len(bands)
    for i, colour in enumerate(bands):
        draw.rectangle((0, round(i * step), W, round((i + 1) * step)), fill=colour)
        if i:  # one dithered row softens each band
            for x in range(i % 2, W, 2):
                draw.point((x, round(i * step) - 1), fill=colour)
    # Sun or moon travels left to right through its half of the day.
    hours = now.hour + now.minute // 15 / 4  # the keyboard's own scene uses the same steps
    light = 6 <= hours < 20
    share = (hours - 6) / 14 if light else ((hours - 20) % 24) / 10
    cx, cy = round(100 + share * 46), round(62 - math.sin(share * math.pi) * 22)
    if part == 'night':
        for i in range(26):
            x, y = (i * 61 + 7) % W, (i * 37 + 3) % 56
            if x > 112 or y > 56 or y < 8:  # keep the clock and date clean
                draw.point((x, y), fill='#fff1fc' if (i + beat // 3) % 7 else '#8f78c4')
        for y in range(-6, 7):
            for x in range(-6, 7):
                if x * x + y * y <= 38 and (x - 3) ** 2 + (y + 2) ** 2 > 30:
                    draw.point((cx + x, cy + y), fill='#f8edd0')
    elif light:
        draw.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill='#ffe49a')
        draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill='#fff6cf')
    if part != 'night':
        for i, y in enumerate((56, 59)):
            x = (beat // 6 + i * 96) % (W + 40) - 30
            tone = '#ffffff' if part == 'day' else '#f7c3c9'
            draw.rectangle((x, y + 3, x + 22, y + 5), fill=tone); draw.rectangle((x + 5, y, x + 14, y + 3), fill=tone)
    draw.polygon([(0, floor), (0, 66), (22, 54), (44, 67), (70, 50), (98, 68), (124, 55), (160, 70), (160, floor)], fill=far)
    draw.polygon([(0, floor), (0, 74), (30, 65), (62, 76), (92, 66), (130, 77), (160, 67), (160, floor)], fill=near)
    draw.rectangle((0, floor, W, H), fill=ground); draw.line((0, floor, W, floor), fill=edge)


def badges(draw, state, right=156, y=4):
    """Windows/Mac mark and Win-key lock, straight from the keyboard's own state."""
    x = right - 9
    body = GOLD if state.locked else MINT
    draw.rectangle((x, y + 4, x + 8, y + 9), fill=body); draw.point((x + 4, y + 6), fill=NIGHT); draw.point((x + 4, y + 7), fill=NIGHT)
    lift = 0 if state.locked else 4
    draw.line((x + 2 + lift, y + 3, x + 2 + lift, y + 1), fill=body); draw.line((x + 3 + lift, y, x + 5 + lift, y), fill=body)
    draw.line((x + 6 + lift, y + 3, x + 6 + lift, y + 1), fill=body)
    x -= 13
    if state.mac:
        for row, bits in enumerate((24, 48, 0, 476, 1022, 2044, 2032, 2032, 2044, 1022, 508)):
            for column in range(11):
                if bits & 1024 >> column:
                    draw.point((x - 1 + column, y - 1 + row), fill=INK)
    else:
        for i, colour in enumerate((PINK, MINT, '#a99bf0', GOLD)):
            left, top = x + i % 2 * 5, y + 1 + i // 2 * 5
            draw.rectangle((left, top, left + 3, top + 3), fill=colour)


def clock_text(state):
    hour = (state.now.hour % 12 or 12) if state.twelve else state.now.hour
    return f'{hour:02d}', f'{state.now.minute:02d}'


def spell(draw, x, base, value, kind, fill, shadow='#2a1d3f'):
    """Character by character with whole-pixel steps, exactly like the keyboard's own renderer."""
    for char in value:
        text(draw, (x, base), char, kind, fill, 'ls', shadow)
        x += round(font(kind).getlength(char))
    return x


def home_top(draw, state):
    """Sky, clock, date, badges and bunny: the part the keyboard can also draw by itself."""
    scene(draw, state.now, state.beat)
    hour, minute = clock_text(state)
    # Fixed cells: the clock never shifts when a digit gets narrower.
    x = 7
    for char in hour + ':' + minute:
        cell = 8 if char == ':' else 17
        if char != ':' or state.now.second % 2 == 0:
            text(draw, (x + cell // 2, 36), char, 'big', INK, 'ms', '#2a1d3f')
        x += cell
    spell(draw, x + 2, 36, f'{state.now.second:02d}', 'title', GOLD)
    if state.twelve:
        spell(draw, x + 2, 22, 'PM' if state.now.hour >= 12 else 'AM', 'small', INK)
    spell(draw, 9, 52, f'{state.now.day} {MONTHS[state.language][state.now.month - 1]} {DAYS[state.language][state.now.weekday()]}', 'body', INK)
    badges(draw, state)
    asleep = state.now.hour < 6
    bunny(draw, 128 if asleep else 18 + abs((state.beat // 2) % 232 - 116), 66, state.beat, asleep)
    if asleep:
        lift = state.beat // 3 % 3
        text(draw, (143, 63 - lift), 'z', 'small', INK, 'ls'); text(draw, (149, 56 - lift), 'z', 'small', DIM, 'ls')


def standalone(state):
    """What the keyboard draws on its own, without any computer (Lavender Quest 0.12.0)."""
    image, draw = canvas()
    home_top(draw, state)
    # The minute fills up; the battery appears once the keyboard reports a charge.
    draw.rectangle((7, 87, 107, 90), fill='#2a1d3f')
    draw.rectangle((7, 87, 7 + state.now.second * 100 // 59, 90), fill=GOLD)
    if 1 <= state.battery <= 100:
        draw.rectangle((116, 85, 127, 91), outline=INK); draw.rectangle((128, 87, 128, 89), fill=INK)
        draw.rectangle((118, 87, 118 + state.battery * 7 // 100, 89), fill=MINT)
        spell(draw, 132, 92, str(state.battery), 'small', INK)
    return image


def home(state):
    image, draw = canvas()
    home_top(draw, state)
    if state.unread:
        label = str(min(99, state.unread)); left = 155 - width(label) - 13
        draw.rectangle((left, 21, left + 9, 27), fill=GOLD); draw.line((left, 21, left + 4, 25), fill='#8a6420'); draw.line((left + 9, 21, left + 5, 25), fill='#8a6420')
        text(draw, (156, 28), label, 'body', INK, 'rs', '#2a1d3f')
    if state.music.playing and state.music.title:
        equaliser(draw, 6, 92, state.beat, GOLD)
        ticker(image, (20, 80, 154, 96), f'{state.music.title}  {state.music.artist}', 'body', INK, state.beat)
    else:
        for left, label, value in ((7, 'CPU', state.cpu), (60, 'RAM', state.ram), (113, 'GPU', state.gpu)):
            if value is not None:
                text(draw, (left, 92), label, 'small', INK, 'ls'); text(draw, (left + 15, 92), f'%{value:.0f}' if state.language == 'tr' else f'{value:.0f}%', 'body', GOLD if value < 85 else RED, 'ls')
    return image


def equaliser(draw, x, base, beat, colour):
    for i in range(4):
        height = (3, 6, 8, 5, 2, 7, 4)[(beat + i * 3) % 7]
        draw.rectangle((x + i * 3, base - height, x + i * 3 + 1, base), fill=colour)


@lru_cache(8)
def _tones(raw, dark):
    """Paper, ink and accent for the player card, tinted by the cover."""
    small = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    strength = lambda c: (lambda h, s, v: s * v)(*colorsys.rgb_to_hsv(*[v / 255 for v in c]))
    hue, sat, _ = colorsys.rgb_to_hsv(*[v / 255 for v in max(small, key=strength)])
    tone = lambda s, v: tuple(round(c * 255) for c in colorsys.hsv_to_rgb(hue, min(sat, s), v))
    if dark:  # paper, ink, soft ink, accent, unplayed bars
        return tone(.55, .15), tone(.06, .98), tone(.25, .72), tone(.55, 1), tone(.45, .36)
    return tone(.10, .97), tone(.60, .16), tone(.40, .46), tone(.85, .72), tone(.22, .80)


def tones(art, dark):
    if art is None:
        art = Image.new('RGB', (8, 8), '#e56fb8')
    return _tones(art.convert('RGB').resize((8, 8)).tobytes(), dark)


def stamp(seconds):
    return f'{int(seconds) // 60}:{int(seconds) % 60:02d}'


@lru_cache(4)
def cover(raw, size):
    """64 px cover with a small palette: looks like pixel art and sends fast."""
    image = Image.frombytes('RGB', size, raw).resize((62, 62), Image.Resampling.LANCZOS)
    return image.quantize(28, dither=Image.Dither.NONE).convert('RGB')


@lru_cache(8)
def waveform(title, count=49):
    """A fixed wave per song, so each song has its own recognisable shape."""
    seed = zlib.crc32(title.encode())
    return [2 + round(4 * abs(math.sin(i * .37 + seed % 7)) + 2.5 * abs(math.sin(i * (1.1 + seed % 5 / 9) + seed % 11))) for i in range(count)]


def music(state):
    song = state.music
    if not song.title:
        image, draw = canvas(); scene(draw, state.now, state.beat); bunny(draw, 74, 66, 0, True)
        text(draw, (80, 12), say(state, 'No music playing'), 'title', INK, 'ma', '#2a1d3f'); text(draw, (80, 36), say(state, 'Play a song to see it here'), 'small', INK, 'ma', '#2a1d3f')
        return image
    dark = not 7 <= state.now.hour < 19
    paper, ink, soft, accent, idle = tones(song.art, dark)
    image, draw = canvas(paper)
    # Cover in a thin ink frame with clipped pixel corners.
    draw.rectangle((5, 4, 68, 67), fill=ink)
    if song.art:
        image.paste(cover(song.art.convert('RGB').tobytes(), song.art.size), (6, 5))
    else:
        draw.rectangle((6, 5, 67, 66), fill=accent)
        draw.ellipse((22, 42, 33, 51), fill=paper); draw.rectangle((31, 18, 33, 47), fill=paper); draw.rectangle((31, 18, 48, 23), fill=paper); draw.rectangle((46, 18, 48, 41), fill=paper); draw.ellipse((37, 36, 48, 45), fill=paper)
    for corner in ((5, 4), (68, 4), (5, 67), (68, 67)):
        draw.point(corner, fill=paper)
    ticker(image, (75, 1, 156, 23), song.title, 'title', ink, state.beat)
    ticker(image, (75, 22, 156, 39), song.artist, 'body', soft, state.beat)
    # Previous, play/pause, next. The middle button shows the real state.
    draw.ellipse((105, 45, 125, 65), fill=ink)
    if song.playing:
        draw.rectangle((111, 50, 113, 60), fill=paper); draw.rectangle((117, 50, 119, 60), fill=paper)
    else:
        for i in range(6):
            draw.line((112 + i, 50 + i, 112 + i, 60 - i), fill=paper)
    for i in range(6):
        draw.line((90 + i, 55 - i, 90 + i, 55 + i), fill=ink); draw.line((140 - i, 55 - i, 140 - i, 55 + i), fill=ink)
    draw.rectangle((87, 50, 88, 60), fill=ink); draw.rectangle((142, 50, 143, 60), fill=ink)
    # The wave is the progress bar: played bars are coloured, the current one dances.
    wave = waveform(song.title)
    share = min(1, song.position / song.length) if song.length > 0 else 0
    head = min(len(wave) - 1, int(share * len(wave)))
    for i, height in enumerate(wave):
        if song.playing and abs(i - head) <= 2:
            height = min(8, height + (0, 2, 1, 3)[(state.beat + i) % 4])
        x = 7 + i * 3
        draw.rectangle((x, 77 - height, x + 1, 76 + height), fill=ink if i == head else accent if i < head else idle)
    if song.length > 0:
        text(draw, (6, 94), stamp(song.position), 'small', soft, 'ls'); text(draw, (155, 94), stamp(song.length), 'small', soft, 'rs')
    return image


def header(draw, title, state):
    draw.rectangle((0, 0, W, 15), fill='#4d3a78'); draw.line((0, 15, W, 15), fill=LINE)
    text(draw, (5, 12), title, 'body', INK, 'ls')
    if state.offline:
        label = say(state, 'offline'); left = 155 - width(label, 'small')
        text(draw, (155, 11), label, 'small', GOLD, 'rs'); draw.rectangle((left - 6, 7, left - 4, 9), fill=GOLD if state.beat % 2 else '#8a6f9c')
    else:
        text(draw, (155, 12), ':'.join(clock_text(state)), 'body', GOLD, 'rs')


def dispatch(state):
    image, draw = canvas(); header(draw, 'DISPATCH', state)
    if not state.chats:
        bunny(draw, 74, 62, 0, True); text(draw, (80, 28), say(state, 'No open chats'), 'title', INK, 'ma'); return image
    for i, chat in enumerate(state.chats[:3]):
        y = 18 + i * 20
        draw.rectangle((3, y, 156, y + 18), fill=PANEL)
        if chat.working:  # a walking dot trail means an answer is on its way
            for n in range(3):
                draw.rectangle((8 + n * 4, y + 8, 9 + n * 4, y + 9), fill=GOLD if state.beat % 3 == n else '#6d5a3c')
        else:
            draw.line((9, y + 9, 11, y + 11), fill=MINT, width=2); draw.line((11, y + 11, 16, y + 5), fill=MINT, width=2)
        status = say(state, 'working' if chat.working else 'ready')
        text(draw, (23, y + 12), clip(chat.name, 125 - width(status, 'small')), 'body', INK, 'ls')
        text(draw, (153, y + 11), status, 'small', GOLD if chat.working else MINT, 'rs')
        if chat.context is not None:
            bar(draw, (23, y + 15, 153, y + 16), chat.context / 100, LILAC if chat.context < 80 else RED)
    if state.usage:
        for left, label, value in ((5, say(state, '5 h'), state.usage[0]), (84, say(state, '7 d'), state.usage[1])):
            text(draw, (left, 90), label, 'small', DIM, 'ls'); start = left + width(label, 'small') + 5
            bar(draw, (start, 85, left + 70, 89), value / 100, MINT if value < 70 else GOLD if value < 90 else RED)
    return image


def rate(value):
    return f'{value / 1048576:.1f} MB' if value >= 1048576 else f'{value / 1024:.0f} KB'


def system(state):
    image, draw = canvas(); header(draw, say(state, 'MY PC'), state)
    heat = lambda value: f'{value:.0f}°C' if value is not None else ''
    rows = [('CPU', state.cpu, PINK, heat(state.cpu_temp)), ('RAM', state.ram, LILAC, f'{state.ram_used:.0f}/{state.ram_total:.0f} GB' if state.ram_total else '')]
    if state.gpu is not None:
        rows.append(('GPU', state.gpu, MINT, heat(state.gpu_temp)))
    for i, (label, value, colour, extra) in enumerate(rows):
        y = 19 + i * 14
        text(draw, (5, y + 8), label, 'small', DIM, 'ls'); bar(draw, (22, y + 3, 86, y + 8), value / 100, colour)
        text(draw, (119, y + 9), f'%{value:.0f}' if state.language == 'tr' else f'{value:.0f}%', 'body', INK, 'rs'); text(draw, (155, y + 8), extra, 'small', GOLD, 'rs')
    draw.rectangle((4, 62, 155, 80), fill=PANEL)
    for i, value in enumerate(state.history[-150:]):
        x = 155 - min(150, len(state.history)) + i
        draw.line((x, 80, x, 80 - round(value / 100 * 17)), fill='#a4568f'); draw.point((x, 80 - round(value / 100 * 17)), fill=PINK)
    for x, sign, value, colour in ((5, 1, state.down, MINT), (84, -1, state.up, GOLD)):
        draw.polygon([(x, 88 - 2 * sign), (x + 6, 88 - 2 * sign), (x + 3, 88 + 2 * sign)], fill=colour)
        text(draw, (x + 10, 92), rate(value) + '/s', 'body', INK, 'ls')
    return image


def gif(state):
    if state.gif:
        return state.gif
    image, draw = canvas(); scene(draw, state.now, state.beat); bunny(draw, 74, 66, state.beat)
    text(draw, (80, 14), say(state, 'GIF screen'), 'title', INK, 'ma', '#2a1d3f'); text(draw, (80, 36), say(state, 'Put files in the gifs folder'), 'small', INK, 'ma', '#2a1d3f')
    return image


def notice(image, state):
    """A card that slides up over any page, then leaves."""
    note = state.notice
    rise = min(1, note.age / .4, max(0, (note.hold - note.age) / .4))
    top = H - round(54 * rise)
    if top >= H:
        return image
    draw = ImageDraw.Draw(image); draw.fontmode = '1'
    draw.rectangle((2, top, 157, H + 4), fill='#fff1fc'); draw.rectangle((3, top + 1, 156, H + 4), fill='#2f2350')
    draw.rectangle((3, top + 1, 156, top + 14), fill='#e56fb8')
    text(draw, (7, top + 11), clip(note.app, 142), 'body', '#2a1030', 'ls')
    if note.body:
        text(draw, (7, top + 14), clip(note.title, 146), 'title', INK); text(draw, (7, top + 47), clip(note.body, 146, 'small'), 'small', '#e4d8ef', 'ls')
    else:
        text(draw, (7, top + 22), clip(note.title, 146), 'title', INK)
    return image


def cassette(state):
    from .templates import _tape
    return _tape(state.beat // 2 % 2)


def nap(state):
    from .templates import _desk
    return _desk(state.beat // 4 % 2)


def resting(state):
    from .templates import _rest
    return _rest(state.beat // 4 % 2)


def draw_page(name, state):
    image = {'home': home, 'music': music, 'cassette': cassette, 'nap': nap, 'resting': resting, 'dispatch': dispatch, 'system': system, 'gif': gif}[name](state)
    return notice(image.copy(), state) if state.notice else image
