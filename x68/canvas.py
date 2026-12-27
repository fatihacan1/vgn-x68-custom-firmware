"""Live canvas for Lavender Quest 0.12.0: draw on the LCD from the computer.

Report 04 / command 1C hex writes the framebuffer in RAM only, never flash, so it
can run all day without wear. Only pixels that changed are sent, packed with the
best of four encodings. If the computer goes quiet, the keyboard returns to its
own clock desktop after the hold time.
"""
from __future__ import annotations

import time
from array import array

from .protocol import ProtocolError

WIDTH, HEIGHT = 160, 96
PIXELS = WIDTH * HEIGHT
COMMAND = 28
RAW, RUNS, TWO, FOUR, COMMIT, RELEASE, GPIO = 0, 1, 2, 3, 16, 17, 18


def packet(mode, at=0, data=b'') -> bytes:
    if not 1 <= len(data) <= 56 or not 0 <= at < PIXELS:
        raise ProtocolError('Invalid canvas packet.')
    out = bytearray(64)
    out[0], out[3], out[4], out[7] = 4, COMMAND, len(data), mode
    out[5:7] = at.to_bytes(2, 'little')
    out[8:8 + len(data)] = data
    out[1:3] = (sum(out[3:]) & 0xFFFF).to_bytes(2, 'little')
    return bytes(out)


def from_image(image) -> array:
    """PIL image (160x96) to RGB565 values."""
    if image.size != (WIDTH, HEIGHT):
        raise ValueError('The canvas is 160x96.')
    raw = image.convert('RGB').tobytes()
    return array('H', [(raw[i] >> 3) << 11 | (raw[i + 1] >> 2) << 5 | raw[i + 2] >> 3 for i in range(0, len(raw), 3)])


def _palette_span(px, at, limit, colours):
    """Longest run from `at` using at most `colours` colours, and its palette."""
    seen, end = {}, at
    while end < limit:
        value = px[end]
        if value not in seen:
            if len(seen) == colours:
                break
            seen[value] = len(seen)
        end += 1
    return end - at, seen


def _best(px, at, end):
    """One packet covering as many pixels from `at` as possible."""
    choices = [(min(28, end - at), RAW, None)]
    runs, pos = [], at
    while pos < end and len(runs) < 18:
        stop = pos
        while stop < end and stop - pos < 255 and px[stop] == px[pos]:
            stop += 1
        runs.append((stop - pos, px[pos])); pos = stop
    choices.append((pos - at, RUNS, runs))
    for mode, colours, capacity, step in ((TWO, 2, 416, 8), (FOUR, 4, 192, 4)):
        # May run past `end` into unchanged pixels to fill the last byte.
        count, palette = _palette_span(px, at, min(PIXELS, at + capacity, end + step - 1), colours)
        count -= count % step
        if count:
            choices.append((count, mode, palette))
    count, mode, extra = max(choices, key=lambda c: c[0])
    if mode == RAW:
        data = b''.join(px[i].to_bytes(2, 'big') for i in range(at, at + count))
    elif mode == RUNS:
        data = b''.join(bytes([n]) + colour.to_bytes(2, 'big') for n, colour in extra)
    else:
        bits, step, slots = (1, 8, 2) if mode == TWO else (2, 4, 4)
        colours = list(extra) + [0] * (slots - len(extra))
        data = bytearray(b''.join(c.to_bytes(2, 'big') for c in colours))
        for i in range(at, at + count, step):
            byte = 0
            for value in px[i:i + step]:
                byte = byte << bits | extra[value]
            data.append(byte)
    return packet(mode, at, bytes(data)), count


def encode(new: array, old: array | None = None) -> list[bytes]:
    """Packets that turn `old` into `new` (everything when old is None)."""
    out, at = [], 0
    while True:
        if old is not None:
            while at < PIXELS and new[at] == old[at]:
                at += 1
        if at >= PIXELS:
            return out
        end, same = at + 1, 0
        if old is None:
            end = PIXELS
        else:  # Short unchanged gaps are cheaper to resend than a new packet.
            for i in range(at + 1, min(PIXELS, at + 4608)):
                if new[i] != old[i]:
                    end, same = i + 1, 0
                else:
                    same += 1
                    if same > 24:
                        break
        data, count = _best(new, at, end)
        out.append(data); at += count


def apply(px: array, data: bytes) -> None:
    """Reference decoder, used by the tests and the emulator check."""
    size, at, mode, body = data[4], data[5] | data[6] << 8, data[7], data[8:8 + data[4]]
    colour = lambda i: body[i] << 8 | body[i + 1]
    if mode == RAW:
        values = [colour(i) for i in range(0, size, 2)]
    elif mode == RUNS:
        values = [colour(i + 1) for i in range(0, size, 3) for _ in range(body[i])]
    else:
        bits, header = (1, 4) if mode == TWO else (2, 8)
        values = [colour((byte >> shift & (1 << bits) - 1) * 2) for byte in body[header:] for shift in range(8 - bits, -1, -bits)]
    px[at:at + len(values)] = array('H', values)


class Canvas:
    """Keeps the keyboard's framebuffer equal to the last frame given to show().

    `exchange(packet) -> 64-byte reply` does the USB transfer.
    """

    def __init__(self, exchange, hold=10):
        self.exchange, self.hold = exchange, hold
        self.shown = None
        self.mode, self.mac, self.locked = 0, False, False
        self.packets = 0

    def _send(self, data):
        reply = self.exchange(data)
        if reply[:8] != data[:8]:
            raise ProtocolError('The keyboard refused a canvas packet.')
        self.packets += 1
        return reply

    def commit(self) -> bool:
        """Show the frame and stay live. False if the desktop had taken over."""
        reply = self._send(packet(COMMIT, data=bytes([self.hold, 0, 0, 0])))
        switched = reply[8] != self.mode
        self.mode, self.mac, self.locked = reply[8], bool(reply[9]), bool(reply[10])
        if switched or not reply[11]:
            self.shown = None  # A screen switch clears the framebuffer; the desktop draws over it.
        return bool(reply[11])

    def show(self, px: array) -> int:
        """Send what changed; returns the number of packets."""
        before = self.packets
        if self.shown is None:
            self.commit()
        for _ in range(2):
            pending = encode(px, self.shown)
            self.shown = None  # Unknown until every packet is acknowledged.
            started = time.monotonic()
            for data in pending:
                if time.monotonic() - started > self.hold / 3:
                    self._send(packet(COMMIT, data=bytes([self.hold, 0, 0, 0])))
                    started = time.monotonic()
                self._send(data)
            self.shown = array('H', px)
            page = self.mode
            if self.commit() or self.mode != page:
                break  # On a switch the caller draws the new page next.
        return self.packets - before

    def release(self):
        self.shown = None
        self._send(packet(RELEASE, data=bytes(4)))

    def gpio(self) -> bytes:
        """48 GPIO register bytes (ports A-F, 8 registers each). Read only."""
        return self._send(packet(GPIO, data=bytes(48)))[8:56]
