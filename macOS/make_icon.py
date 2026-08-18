#!/usr/bin/env python3
"""生成 TurboDown 应用图标 v2：立体渐变底板 + 高光 + 内描边 + 箭头投影。"""
import zlib, struct, binascii, os, math, time

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.iconset")
W = 2048  # 超采样主图
C = W / 2
HALF = 896
R = 370
C1 = (0x38, 0xE1, 0xFF)   # 电光青
C2 = (0x7C, 0x6C, 0xFF)   # 靛紫
EDGE = (0x04, 0x07, 0x10)  # 外缘深色

# 箭头形状（2048 坐标）
BAR = (984, 330, 1064, 1150, 40)            # 竖杆（胶囊，圆头半径 40）
TRI = [(1024, 1350), (794, 1160), (1254, 1160)]
TRAY = (680, 1390, 1368, 1462, 36)          # 托盘横条
SHADOW_OFF = (16, 22)                        # 箭头投影偏移


def sd_rrect(px, py, x0, y0, x1, y1, r):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hw, hh = (x1 - x0) / 2 - r, (y1 - y0) / 2 - r
    qx = abs(px - cx) - hw
    qy = abs(py - cy) - hh
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r


def sd_plate(px, py):
    return sd_rrect(px, py, C - HALF, C - HALF, C + HALF, C + HALF, R)


def pt_in_tri(px, py, tri):
    (x1, y1), (x2, y2), (x3, y3) = tri
    d1 = (px - x2) * (y1 - y2) - (x1 - x2) * (py - y2)
    d2 = (px - x3) * (y2 - y3) - (x2 - x3) * (py - y3)
    d3 = (px - x1) * (y3 - y1) - (x3 - x1) * (py - y1)
    return not (((d1 < 0) or (d2 < 0) or (d3 < 0)) and ((d1 > 0) or (d2 > 0) or (d3 > 0)))


def shape_cov(px, py):
    """白色箭头覆盖率（含圆头矩形 SDF + 三角 2x2 抗锯齿）"""
    c = 0.0
    for ox in (0.25, 0.75):
        for oy in (0.25, 0.75):
            x, y = px + ox, py + oy
            if sd_rrect(x, y, *BAR) <= 0 or pt_in_tri(x, y, TRI) or sd_rrect(x, y, *TRAY) <= 0:
                c += 0.25
    return c


def shadow_cov(px, py):
    """箭头投影覆盖率（偏移后的形状，无抗锯齿即可，降采样会柔化）"""
    x, y = px - SHADOW_OFF[0], py - SHADOW_OFF[1]
    return 1.0 if (sd_rrect(x, y, *BAR) <= 0 or pt_in_tri(x, y, TRI) or sd_rrect(x, y, *TRAY) <= 0) else 0.0


def render_master():
    t0 = time.time()
    buf = bytearray(W * W * 4)
    spec_cx, spec_cy, spec_r = 0.30 * W, 0.24 * W, 0.46 * W
    for y in range(W):
        yy = y + 0.5
        v = yy / W
        base = y * W * 4
        for x in range(W):
            xx = x + 0.5
            sd = sd_plate(xx, yy)
            cov = max(0.0, min(1.0, 0.5 - sd))
            i = base + x * 4
            if cov <= 0:
                continue
            # 底板：对角渐变 + 垂直加深
            t = (xx + yy) / (2.0 * W)
            r = (C1[0] + (C2[0] - C1[0]) * t) / 255.0
            g = (C1[1] + (C2[1] - C1[1]) * t) / 255.0
            b = (C1[2] + (C2[2] - C1[2]) * t) / 255.0
            depth = 1.0 - 0.16 * v
            r *= depth; g *= depth; b *= depth
            # 左上高光（柔和径向）
            dx, dy = xx - spec_cx, yy - spec_cy
            d2 = (dx * dx + dy * dy) / (spec_r * spec_r)
            if d2 < 9.0:
                hl = math.exp(-d2) * 0.20
                r += (1 - r) * hl; g += (1 - g) * hl; b += (1 - b) * hl
            # 内侧描边光（边缘内 3-14px 的亮线）
            if -14.0 < sd < -3.0:
                k = 1.0 - abs(sd + 8.5) / 5.5
                rim = 0.13 * max(0.0, k)
                r += (1 - r) * rim; g += (1 - g) * rim; b += (1 - b) * rim
            # 外缘暗描边
            if 0.0 < sd < 6.0:
                k = 1.0 - sd / 6.0
                er = EDGE[0] / 255.0 + (r - EDGE[0] / 255.0) * (1 - 0.55 * k)
                eg = EDGE[1] / 255.0 + (g - EDGE[1] / 255.0) * (1 - 0.55 * k)
                eb = EDGE[2] / 255.0 + (b - EDGE[2] / 255.0) * (1 - 0.55 * k)
                r, g, b = er, eg, eb
            # 底部轻微暗角
            if y > 0.72 * W:
                vig = min(0.16, (y - 0.72 * W) / (0.28 * W) * 0.16)
                r *= 1 - vig; g *= 1 - vig; b *= 1 - vig
            # 箭头投影（黑色 30%）
            sc = shadow_cov(xx, yy)
            if sc > 0:
                r *= 1 - 0.30 * sc; g *= 1 - 0.30 * sc; b *= 1 - 0.30 * sc
            # 白色箭头（带轻微上下渐变）
            ac = shape_cov(xx, yy)
            if ac > 0:
                aw = 1.0 - 0.10 * (1 - v)  # 底部略暗
                r = aw + (r - aw) * (1 - ac)
                g = aw + (g - aw) * (1 - ac)
                b = aw + (b - aw) * (1 - ac)
            buf[i] = int(min(255, r * 255)); buf[i + 1] = int(min(255, g * 255))
            buf[i + 2] = int(min(255, b * 255)); buf[i + 3] = int(cov * 255)
    print("渲染完成: %.1fs" % (time.time() - t0))
    return buf


def downsample(buf, src, dst):
    out = bytearray(dst * dst * 4)
    for y in range(dst):
        for x in range(dst):
            sr = sg = sb = sa = 0
            for oy in (0, 1):
                for ox in (0, 1):
                    i = ((y * 2 + oy) * src + (x * 2 + ox)) * 4
                    a = buf[i + 3] / 255.0
                    sr += buf[i] * a; sg += buf[i + 1] * a; sb += buf[i + 2] * a; sa += a
            o = (y * dst + x) * 4
            if sa > 0:
                out[o] = int(sr / sa); out[o + 1] = int(sg / sa); out[o + 2] = int(sb / sa)
            out[o + 3] = int(sa / 4.0 * 255)
    return out


def write_png(path, w, h, rgba):
    def chunk(typ, data):
        return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", binascii.crc32(typ + data) & 0xFFFFFFFF)
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += rgba[y * w * 4:(y + 1) * w * 4]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main():
    os.makedirs(OUT, exist_ok=True)
    master = render_master()
    sizes = [("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
             ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
             ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
             ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
             ("icon_512x512.png", 512), ("icon_512x512@2x.png", 1024)]
    cur, cur_size = master, W
    cache = {}
    for name, size in sizes:
        if size not in cache:
            while cur_size > size:
                cur = downsample(cur, cur_size, cur_size // 2)
                cur_size //= 2
                cache[cur_size] = cur
        write_png(os.path.join(OUT, name), size, size, cache[size])
        print("  ✓", name)
    print("iconset 完成:", OUT)


if __name__ == "__main__":
    main()
