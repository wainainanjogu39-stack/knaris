"""Minimal QR Code encoder (byte mode, error correction level M, versions 1-10) -> SVG. Standard library only."""
EC_M = {1: (10, 1, 16, 0, 0), 2: (16, 1, 28, 0, 0), 3: (26, 1, 44, 0, 0), 4: (18, 2, 32, 0, 0), 5: (24, 2, 43, 0, 0), 6: (16, 4, 27, 0, 0),
        7: (18, 4, 31, 0, 0), 8: (22, 2, 38, 2, 39), 9: (22, 3, 36, 2, 37), 10: (26, 4, 43, 1, 44)}  # ecc/block, g1 blocks, g1 data cw, g2 blocks, g2 data cw
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x; LOG[_x] = _i; _x <<= 1
    if _x & 256: _x ^= 0x11D
for _i in range(255, 512): EXP[_i] = EXP[_i - 255]


def _mul(a, b): return 0 if not a or not b else EXP[LOG[a] + LOG[b]]


def _rs(data, n):
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c; nxt[j + 1] ^= _mul(c, EXP[i])
        gen = nxt
    rem = [0] * n
    for b in data:
        f = b ^ rem[0]; rem = rem[1:] + [0]
        for i in range(n): rem[i] ^= _mul(gen[i + 1], f)
    return rem


def _capacity(v):
    e, b1, d1, b2, d2 = EC_M[v]; return b1 * d1 + b2 * d2


def _bch(data, poly, bits):
    v = data << bits
    for i in range(v.bit_length() - 1, bits - 1, -1):
        if v >> i & 1: v ^= poly << (i - bits)
    return (data << bits) | v


def make(text):
    raw = text.encode("utf-8")
    v = next((v for v in range(1, 11) if _capacity(v) >= len(raw) + 3), None)
    if v is None: raise ValueError("text too long for QR encoder")
    bits = "0100" + format(len(raw), "08b" if v < 10 else "016b") + "".join(format(b, "08b") for b in raw)
    cap = _capacity(v) * 8
    bits += "0" * min(4, cap - len(bits)); bits += "0" * (-len(bits) % 8)
    cw = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(cw) < _capacity(v): cw.append(pad[(len(cw) - len(bits) // 8) % 2])
    ecc, b1, d1, b2, d2 = EC_M[v]
    blocks, pos = [], 0
    for n in [d1] * b1 + [d2] * b2:
        blocks.append(cw[pos:pos + n]); pos += n
    eccs = [_rs(b, ecc) for b in blocks]
    final = [blk[i] for i in range(max(map(len, blocks))) for blk in blocks if i < len(blk)] + [e[i] for i in range(ecc) for e in eccs]
    stream = "".join(format(b, "08b") for b in final) + "0" * {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}[v]
    n = 17 + 4 * v
    M = [[None] * n for _ in range(n)]
    def put(r, c, val):
        if 0 <= r < n and 0 <= c < n: M[r][c] = val
    def finder(r, c):
        for i in range(-1, 8):
            for j in range(-1, 8):
                put(r + i, c + j, 0 <= i <= 6 and 0 <= j <= 6 and (i in (0, 6) or j in (0, 6) or (2 <= i <= 4 and 2 <= j <= 4)))
    finder(0, 0); finder(0, n - 7); finder(n - 7, 0)
    for i in range(8, n - 8): put(6, i, i % 2 == 0); put(i, 6, i % 2 == 0)
    ap = ALIGN[v]
    for r in ap:
        for c in ap:
            if (r == 6 and c == 6) or (r == 6 and c == ap[-1]) or (r == ap[-1] and c == 6): continue
            for i in range(-2, 3):
                for j in range(-2, 3): M[r + i][c + j] = max(abs(i), abs(j)) != 1
    M[n - 8][8] = True
    reserved = [[M[r][c] is not None for c in range(n)] for r in range(n)]
    for i in range(9):
        for pr, pc in ((8, i), (i, 8)): reserved[pr][pc] = True
    for i in range(8): reserved[8][n - 1 - i] = True; reserved[n - 1 - i][8] = True
    if v >= 7:
        for i in range(6):
            for j in range(3): reserved[i][n - 11 + j] = True; reserved[n - 11 + j][i] = True
    masks = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
             lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]
    def build(mask):
        G = [row[:] for row in M]; i = 0; up = True; c = n - 1
        while c > 0:
            if c == 6: c -= 1
            for k in range(n):
                r = (n - 1 - k) if up else k
                for cc in (c, c - 1):
                    if not reserved[r][cc]:
                        bit = i < len(stream) and stream[i] == "1"; i += 1
                        G[r][cc] = bit != masks[mask](r, cc)
            up = not up; c -= 2
        fmt = _bch((0b00 << 3) | mask, 0b10100110111, 10) ^ 0b101010000010010   # EC level M = 00
        for i in range(15):
            b = bool(fmt >> i & 1)
            if i < 6: G[i][8] = b
            elif i < 8: G[i + 1][8] = b
            else: G[n - 15 + i][8] = b
            if i < 8: G[8][n - 1 - i] = b
            elif i < 9: G[8][15 - i] = b
            else: G[8][14 - i] = b
        if v >= 7:
            ver = _bch(v, 0b1111100100101, 12)
            for i in range(18):
                b = bool(ver >> i & 1); G[i // 3][n - 11 + i % 3] = b; G[n - 11 + i % 3][i // 3] = b
        return G
    def penalty(G):
        p = 0
        for g in (G, list(map(list, zip(*G)))):
            for row in g:
                run = 1
                for i in range(1, n):
                    if row[i] == row[i - 1]: run += 1
                    else:
                        p += run - 2 if run >= 5 else 0; run = 1
                p += run - 2 if run >= 5 else 0
        for r in range(n - 1):
            for c in range(n - 1):
                if G[r][c] == G[r + 1][c] == G[r][c + 1] == G[r + 1][c + 1]: p += 3
        dark = sum(map(sum, G)); p += abs(dark * 20 // (n * n) - 10) * 10
        return p
    return min((build(m) for m in range(8)), key=penalty)


def svg(text, scale=6, quiet=4):
    G = make(text); n = len(G); size = (n + 2 * quiet) * scale
    rects = "".join(f'<rect x="{(c + quiet) * scale}" y="{(r + quiet) * scale}" width="{scale}" height="{scale}"/>' for r in range(n) for c in range(n) if G[r][c])
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}"><rect width="100%" height="100%" fill="#fff"/><g fill="#000">{rects}</g></svg>'
