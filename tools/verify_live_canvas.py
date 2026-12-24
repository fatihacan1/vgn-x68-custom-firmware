"""Emulate command 1C hex (live canvas) of a native display build. No keyboard access.

Runs the real RV32 code: every encoding against the reference decoder, bounds and
malformed packets, register preservation, write scopes, the live hold and its
expiry, clock continuity, and that media never draws over a live frame.
"""
from pathlib import Path
import argparse, json, random, sys
from array import array
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn import riscv_const as R
from x68 import canvas

PACKET, FB, PARAM, LIVE = 0x89400, 0x819E0, 0x80550, 0x80D92
REGS = [getattr(R, 'UC_RISCV_REG_' + n) for n in ['RA', *[f'T{i}' for i in range(7)], *[f'A{i}' for i in range(8)], *[f'S{i}' for i in range(12)]]]
STATE = [(0x9F000, 0x9FF00), (0x80B80, 0x80B87), (0x80D8C, 0x80D93), (0x80C9A, 0x80C9B)]


class Keyboard:
    def __init__(self, payload):
        uc = self.uc = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        uc.mem_map(0, 0x100000); uc.mem_map(0x20000000, 0x40000); uc.mem_map(0x80140000, 0x1000)
        uc.mem_write(0x20000000, payload); uc.mem_write(0x1200, payload[0x12B0:0xA0B4])
        uc.mem_write(0xBB4, (0x11000).to_bytes(4, 'little')); uc.mem_write(0x11000, bytes.fromhex('67800000'))
        uc.mem_write(0x80573, bytes([0x42, 0x35, 0x03, 7, 0x18, 0x10])); uc.mem_write(0x80140300, bytes(range(48)))
        uc.reg_write(R.UC_RISCV_REG_GP, 0x80800)
        self.tick = 16000000; uc.mem_write(0x80140200, self.tick.to_bytes(4, 'little')); self.flash_reads = 0; self.scope = []
        self.entry = {n: int.from_bytes(payload[0x1E72C + 4 * n:0x1E730 + 4 * n], 'little') for n in (24, 28)}
        uc.hook_add(UC_HOOK_CODE, self.hardware); uc.hook_add(UC_HOOK_MEM_WRITE, self.write)

    def run_timer(self):
        """The real timer moves between two reads; a frozen one hid a 268 second error."""
        def read(uc, access, address, size, value, user):
            self.tick += 160; uc.mem_write(0x80140200, (self.tick & 0xFFFFFFFF).to_bytes(4, 'little'))
        self.uc.hook_add(UC_HOOK_MEM_READ, read, begin=0x80140200, end=0x80140203)

    def hardware(self, uc, address, size, user):
        if address == 0x6EAC:
            uc.mem_write(0x80C9A, b'\0')
        elif address == 0x11000:
            self.flash_reads += 1; uc.mem_write(FB, b'\x07' * 30720)
        else:
            return
        uc.reg_write(R.UC_RISCV_REG_PC, uc.reg_read(R.UC_RISCV_REG_RA))

    def write(self, uc, access, address, size, value, user):
        assert any(lo <= address and address + size <= hi for lo, hi in self.scope), f'Out-of-scope write {address:08X}'

    def render(self, seconds=0):
        self.tick += int(seconds * 16000000); self.uc.mem_write(0x80140200, (self.tick & 0xFFFFFFFF).to_bytes(4, 'little'))
        self.scope = STATE + [(FB, FB + 30720), (0x80D20, 0x80D21), (0x80D49, 0x80D4A), (0x80D82, 0x80D83)]
        self.uc.reg_write(R.UC_RISCV_REG_SP, 0x9FF00); self.uc.reg_write(R.UC_RISCV_REG_RA, 0x10000)
        self.uc.emu_start(0x7110, 0x10000, count=3000000)
        assert self.uc.reg_read(R.UC_RISCV_REG_PC) == 0x10000 and self.uc.reg_read(R.UC_RISCV_REG_SP) == 0x9FF00

    def command(self, data, scope=()):
        uc = self.uc; uc.mem_write(PACKET, bytes(data)); uc.reg_write(R.UC_RISCV_REG_SP, 0x9FF00)
        saved = {r: 0x12345600 + i for i, r in enumerate(REGS)}; saved[R.UC_RISCV_REG_S0] = PACKET
        for r, v in saved.items(): uc.reg_write(r, v)
        self.scope = STATE + [(PACKET + 7, PACKET + 64), *scope]
        uc.emu_start(self.entry[data[3]], 0x2001B8A0, count=200000)
        assert uc.reg_read(R.UC_RISCV_REG_PC) == 0x2001B8A0, 'Did not rejoin the stock reply path'
        assert all(uc.reg_read(r) == v for r, v in saved.items()) and uc.reg_read(R.UC_RISCV_REG_SP) == 0x9FF00, 'Register changed'
        return bytes(uc.mem_read(PACKET, 64))

    def draw(self, data):
        return self.command(data, [(FB, FB + 30720)])

    frame = lambda self: bytes(self.uc.mem_read(FB, 30720))
    live = lambda self: self.uc.mem_read(LIVE, 1)[0]


def commit(seconds): return canvas.packet(16, data=bytes([seconds, 0, 0, 0]))
def big_endian(px): return b''.join(v.to_bytes(2, 'big') for v in px)


def scenes():
    rng = random.Random(68)
    flat = array('H', [0x1234]) * canvas.PIXELS
    noise = array('H', [rng.randrange(65536) for _ in range(canvas.PIXELS)])
    two = array('H', [rng.choice((1, 0xFFFF)) for _ in range(canvas.PIXELS)])
    four = array('H', [rng.choice((1, 2, 3, 0xF800)) for _ in range(canvas.PIXELS)])
    patch = array('H', four)
    for y in range(40, 70):
        for x in range(150, 160): patch[y * 160 + x] = rng.randrange(65536)
    patch[-1] = 7
    return [('flat', flat), ('noise', noise), ('two-colour', two), ('four-colour', four), ('patch', patch), ('flat-again', flat)]


def verify(payload):
    results = []; ok = lambda case, **info: results.append({'case': case, 'passed': True, **info})
    k = Keyboard(payload)
    raw = canvas.packet(0, 0, b'\x12\x34')
    assert k.draw(raw)[7] == 255 and k.frame() == bytes(30720); ok('draw-refused-before-commit')
    k.render(); desktop = k.frame(); assert any(desktop) and k.live() & 252 == 164
    reply = k.command(commit(5)); assert reply[8:12] == bytes(4) and k.live() == 5; ok('first-commit')
    # The production Canvas class drives the emulated keyboard.
    screen = canvas.Canvas(lambda d: k.draw(d), hold=10)
    for name, px in scenes():
        count = screen.show(px); assert k.frame() == big_endian(px), name; k.render(.1); assert k.frame() == big_endian(px), name
        ok('scene-' + name, packets=count)
    good = k.frame()
    for name, data in [('past-end', canvas.packet(0, 15359, b'\1\2\3\4')), ('odd-raw', canvas.packet(0, 0, b'\1')), ('zero-run', canvas.packet(1, 0, b'\0\1\2')),
                       ('runs-past-end', canvas.packet(1, 15200, b'\xff\1\2')), ('palette-only', canvas.packet(2, 0, bytes(4))), ('bits-past-end', canvas.packet(3, 15357, bytes(9))),
                       ('unknown-mode', canvas.packet(4, 0, b'\1\2')), ('hold-zero', commit(0)), ('hold-121', commit(121)), ('commit-length', canvas.packet(16, 0, b'\5')), ('gpio-length', canvas.packet(18, 0, bytes(47)))]:
        assert k.draw(data)[7] == 255 and k.frame() == good, name; ok('refused-' + name)
    for size in (0, 57, 255):
        bad = bytearray(raw); bad[4] = size; assert k.draw(bad)[7] == 255 and k.frame() == good; ok(f'refused-size-{size}')
    far = bytearray(raw); far[5:7] = b'\xff\xff'; assert k.draw(far)[7] == 255 and k.frame() == good; ok('refused-offset-ffff')
    rng = random.Random(1)
    for _ in range(1500):  # Any packet: either refused, or writes inside the framebuffer.
        data = bytearray(rng.randbytes(64)); data[0], data[3], data[7] = 4, 28, rng.choice((0, 1, 2, 3, 16, 17, 18, 19, data[7])); k.draw(data)
    ok('fuzz-1500-packets')
    # Live state: reply, media kept away, expiry, clock still right.
    k = Keyboard(payload); k.render(); k.uc.mem_write(PARAM + 33, b'\4'); k.uc.mem_write(PARAM + 34, b'\2'); k.uc.mem_write(PARAM + 42, (125).to_bytes(2, 'little'))
    k.uc.mem_write(PARAM + 27, b'\xff'); k.uc.mem_write(PARAM + 21, b'\xff')
    reply = k.command(commit(3)); assert reply[8:12] == bytes([4, 255, 255, 0]); assert k.command(commit(3))[11] == 3
    before = k.frame(); k.render(1); k.render(1); assert k.live() == 1 and k.frame() == before and not k.flash_reads; ok('live-frame-owns-screen')
    k.render(1); k.render(); assert k.flash_reads == 1; ok('expiry-returns-to-media')
    k = Keyboard(payload); k.render(); plain = Keyboard(payload); plain.render()
    k.command(commit(4)); [k.render(1.5) for _ in range(4)]; k.render(); plain.render(6); plain.render()
    assert k.frame() == plain.frame(); ok('clock-continues-while-live')
    k.command(commit(60)); held = k.frame(); clock = bytearray(64); clock[0], clock[3], clock[4] = 4, 24, 6; clock[8:14] = bytes([0x10, 0x20, 0x21, 4, 0x24, 0x12])
    k.command(clock, [(0x80573, 0x80579)]); k.render(); assert k.live() == 60 and k.frame() == held; ok('clock-sync-keeps-live-frame')
    k.command(canvas.packet(17, 0, bytes(4))); k.render(); k.render()
    fresh = Keyboard(payload); fresh.tick = k.tick; fresh.uc.mem_write(0x80573, bytes(clock[8:14])); fresh.render(); assert k.frame() == fresh.frame(); ok('release-shows-synced-desktop')
    k = Keyboard(payload); k.uc.mem_write(0x80D8C, bytes(7)); k.command(commit(1)); k.render(1.1); k.render(); fresh = Keyboard(payload); fresh.render(); fresh.render(1.1); fresh.render(); assert k.frame() == fresh.frame(); ok('commit-before-first-desktop')
    for live in (False, True):
        k = Keyboard(payload); k.run_timer(); k.render(); k.render(1)
        if live: k.command(commit(5)); k.render(1)
        k.command(clock, [(0x80573, 0x80579)])
        if live: k.command(canvas.packet(17, 0, bytes(4)))
        k.render(.3); k.render(.3)
        elapsed = int.from_bytes(k.uc.mem_read(0x80B84, 3), 'little'); assert elapsed <= 1, f'Clock jumped {elapsed} s after a sync'
    ok('sync-with-a-moving-timer')
    # Fn lookup: every key cell, both tables, default and chosen screen keys.
    tables = {0x2001D31C: payload[0x1D31C:0x1D398], 0x2001CCE8: payload[0x1CCE8:0x1CD64]}
    for (previous, following), (base, table) in ((a, b) for a in ((0, 0), (0x3E, 0x3F), (0x2A, 0x29), (0x31, 0), (0, 0x4B)) for b in tables.items()):
        cells = list(table[::4]); assert len(cells) == 31 and (cells.count(0x29), cells.count(0x2A)) == (1, 1)
        for magic in (ord('Y'), ord('X'), 0):
         up, down = (previous or 0x29, following or 0x2A) if magic == ord('Y') else (0x29, 0x2A)
         for cell in range(256):
             want = 0x29 if cell == up else 0x2A if cell == down else None if cell in (0x29, 0x2A) else cell
             index = cells.index(want) if want in cells else 31
             uc = k.uc; k.scope = [(0x9F000, 0x9FF00)]
             uc.mem_write(PARAM + 45, bytes([magic, previous | (cell & 1) << 7, following])); uc.mem_write(0x9FF08, base.to_bytes(4, 'little'))
             saved = {r: 0x5500 + i for i, r in enumerate(REGS)}; saved[R.UC_RISCV_REG_A4] = cell
             for r, v in saved.items(): uc.reg_write(r, v)
             uc.reg_write(R.UC_RISCV_REG_SP, 0x9FF00)
             target = 0x20011424 if index < 31 else 0x2001150C
             uc.emu_start(0x20011400, target, count=600)
             assert uc.reg_read(R.UC_RISCV_REG_PC) == target and uc.reg_read(R.UC_RISCV_REG_SP) == 0x9FF00, (hex(cell), index)
             changed = {R.UC_RISCV_REG_A1, R.UC_RISCV_REG_A2, R.UC_RISCV_REG_A3, R.UC_RISCV_REG_A5}
             assert all(uc.reg_read(r) == v for r, v in saved.items() if r not in changed)
             last = min(index, 30)
             assert [uc.reg_read(getattr(R, 'UC_RISCV_REG_' + n)) for n in ('A1', 'A2', 'A3', 'A5')] == [base, base + 4 * (last + 1), cell if index < 31 else cells[30], index]
    ok('fn-lookup-all-cells')
    assert all(t[i + 1:i + 4] == bytes([0xA0, 0x48, 0 if t[i] == 0x29 else 0xFF]) for t in tables.values() for i in range(0, 124, 4) if t[i] in (0x29, 0x2A))
    # Stock mode stepping with the frame-count condition removed: 0..4 both ways.
    for step, order in ((0xFF, [1, 2, 3, 4, 0]), (0, [4, 3, 2, 1, 0])):
        for frames in (0, 8):
            k.uc.mem_write(PARAM + 33, bytes([0, frames]))
            for expected in order:
                k.uc.reg_write(R.UC_RISCV_REG_A6, PARAM); k.uc.reg_write(R.UC_RISCV_REG_T3, step); k.scope = [(PARAM + 33, PARAM + 34), (0x9F000, 0x9FF00)]; k.uc.reg_write(R.UC_RISCV_REG_SP, 0x9FF00)
                k.uc.emu_start(0x2001212C, 0x20012150, count=300); assert k.uc.mem_read(PARAM + 33, 1)[0] == expected
    ok('screen-keys-step-through-five-pages')
    for removed in range(16):  # every combination of removed screens, both ways, from every mode
        table = b''.join(b'\xff\0\0\0' if removed >> i & 1 else bytes([0, i & 1, 100, 0]) for i in range(4)); k.uc.mem_write(PARAM + 45, b'Y\0\0' + table)
        there = [0] + [m for m in range(1, 5) if not removed >> (m - 1) & 1]
        for start in (*range(5), 200):
            for step in (0, 0xFF):
                k.uc.mem_write(PARAM + 33, bytes([start])); k.uc.reg_write(R.UC_RISCV_REG_A6, PARAM); k.uc.reg_write(R.UC_RISCV_REG_T3, step); k.uc.reg_write(R.UC_RISCV_REG_SP, 0x9FF00)
                k.uc.reg_write(R.UC_RISCV_REG_T0, 77); k.uc.reg_write(R.UC_RISCV_REG_T1, 78); k.uc.emu_start(0x2001212C, 0x20012150, count=300)
                want = next((m for m in there if m > start), 0) if step else next((m for m in reversed(there) if m < start), there[-1])
                assert k.uc.mem_read(PARAM + 33, 1)[0] == want, (removed, start, step); assert [k.uc.reg_read(r) for r in (R.UC_RISCV_REG_T0, R.UC_RISCV_REG_T1, R.UC_RISCV_REG_SP)] == [77, 78, 0x9FF00]
    ok('removed-screens-are-skipped')
    # Backlight while the computer sleeps. PE5-7 (key matrix) must never change.
    for keep in (False, True):
        k = Keyboard(payload); k.uc.mem_map(0x80100000, 0x1000); k.uc.mem_write(PARAM + 45, bytes([ord('Y'), 0, 128 if keep else 0])); light = lambda: k.uc.mem_read(0x80140323, 1)[0]
        STATE.append((0x80140323, 0x80140324))
        k.uc.mem_write(0x80140323, b'\xa2'); k.render(); assert light() == 0xA2
        k.uc.mem_write(0x8010080F, b'\x85'); k.render(5); assert light() == 0xA2  # not on USB: untouched
        k.uc.mem_write(0x80D97, b'\1'); k.uc.mem_write(0x80D84, ((k.tick & 0xFFFFFFFF) | 1).to_bytes(4, 'little'))
        k.render(1); assert light() == 0xA2
        k.render(2.5); assert light() == (0xA2 if keep else 0xA0)
        k.uc.mem_write(0x80D84, bytes(4)); k.uc.mem_write(0x80CFE, b'\1'); k.render(1); assert light() == (0xA2 if keep else 0xA0)
        k.uc.mem_write(0x8010080F, b'\5'); k.render(.1); assert light() == 0xA2
        STATE.pop()
    ok('backlight-follows-computer-sleep')
    k = Keyboard(payload); k.render()
    assert k.command(canvas.packet(18, 0, bytes(48)))[8:56] == bytes(range(48)); ok('gpio-read-only')
    seen = k.frame()
    assert b''.join(k.command(canvas.packet(19, at, bytes(48)))[8:56] for at in range(0, 15360, 24)) == seen == k.frame()
    assert k.command(canvas.packet(19, 15337, bytes(48)))[7] == 255 and k.command(canvas.packet(19, 0, bytes(47)))[7] == 255; ok('framebuffer-read')
    return {'device_test': False, 'cases': results}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--folder', type=Path, default=ROOT / 'reports/live-canvas'); a = p.parse_args()
    result = verify((a.folder / 'x68-v0113-pixel-desktop.bin').read_bytes())
    (a.folder / 'live-canvas-emulation.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    for case in result['cases']: print(json.dumps(case))
