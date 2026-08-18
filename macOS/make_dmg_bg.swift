// TurboDown DMG 背景图生成器
// 用法: make_dmg_bg <输出.png> [版本号]
import AppKit

let outPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "/tmp/dmg-bg.png"
let version = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "1.1.0"

let W: CGFloat = 1320, H: CGFloat = 880   // Retina 双倍尺寸，Finder 自动缩放

let image = NSImage(size: NSSize(width: W, height: H))
image.lockFocus()

// ---------- 背景渐变（深海军蓝 → 更深） ----------
let grad = NSGradient(colors: [
    NSColor(calibratedRed: 0.078, green: 0.106, blue: 0.180, alpha: 1.0),
    NSColor(calibratedRed: 0.027, green: 0.043, blue: 0.086, alpha: 1.0),
])!
grad.draw(in: NSRect(x: 0, y: 0, width: W, height: H), angle: -55)

// ---------- 品牌光晕（左下青 / 右上紫） ----------
func glow(_ cx: CGFloat, _ cy: CGFloat, _ r: CGFloat, _ color: NSColor) {
    guard let ctx = NSGraphicsContext.current?.cgContext else { return }
    let colors = [color.withAlphaComponent(0.20).cgColor, color.withAlphaComponent(0.0).cgColor] as CFArray
    let g = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: colors, locations: [0.0, 1.0])!
    ctx.drawRadialGradient(g,
                           startCenter: CGPoint(x: cx, y: cy), startRadius: 0,
                           endCenter: CGPoint(x: cx, y: cy), endRadius: r,
                           options: [])
}
glow(100, 60, 460, NSColor(calibratedRed: 0.22, green: 0.88, blue: 1.0, alpha: 1))
glow(1230, 820, 520, NSColor(calibratedRed: 0.49, green: 0.42, blue: 1.0, alpha: 1))

// ---------- 左上 Logo ----------
func roundedPath(_ rect: NSRect, _ radius: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)
}
let logoRect = NSRect(x: 110, y: 700, width: 110, height: 110)
let logoPath = roundedPath(logoRect, 30)
let logoGrad = NSGradient(colors: [
    NSColor(calibratedRed: 0.22, green: 0.88, blue: 1.0, alpha: 1.0),
    NSColor(calibratedRed: 0.49, green: 0.42, blue: 1.0, alpha: 1.0),
])!
logoGrad.draw(in: logoPath, angle: 60)
// 白色下载箭头
func stroke(_ points: [NSPoint], _ width: CGFloat) {
    let p = NSBezierPath()
    p.move(to: points[0])
    for pt in points.dropFirst() { p.line(to: pt) }
    p.lineWidth = width
    p.lineCapStyle = .round
    p.lineJoinStyle = .round
    NSColor(calibratedRed: 0.02, green: 0.04, blue: 0.09, alpha: 1.0).setStroke()
    p.stroke()
}
stroke([NSPoint(x: 165, y: 770), NSPoint(x: 165, y: 720)], 22)                       // 竖杆
stroke([NSPoint(x: 165, y: 712), NSPoint(x: 140, y: 688), NSPoint(x: 190, y: 688), NSPoint(x: 165, y: 712)], 20) // 箭头
stroke([NSPoint(x: 128, y: 676), NSPoint(x: 202, y: 676)], 18)                       // 托盘

// ---------- 标题 ----------
let title = NSAttributedString(string: "TurboDown", attributes: [
    .font: NSFont.systemFont(ofSize: 104, weight: .bold),
    .foregroundColor: NSColor(calibratedRed: 0.94, green: 0.96, blue: 1.0, alpha: 1.0),
])
title.draw(at: NSPoint(x: 250, y: 718))

let subtitle = NSAttributedString(string: "极速下载器 · 免费不限速 · 断点续传", attributes: [
    .font: NSFont.systemFont(ofSize: 34, weight: .medium),
    .foregroundColor: NSColor(calibratedRed: 0.55, green: 0.62, blue: 0.78, alpha: 1.0),
])
subtitle.draw(at: NSPoint(x: 254, y: 664))

// ---------- 中部引导（图标放置区域） ----------
// 两个虚线占位框：左侧 App，右侧 Applications
func dashedBox(_ rect: NSRect, _ label: String) {
    let p = roundedPath(rect, 26)
    p.lineWidth = 3
    p.setLineDash([14, 10], count: 2, phase: 0)
    NSColor(calibratedRed: 0.35, green: 0.44, blue: 0.62, alpha: 0.55).setStroke()
    p.stroke()
    let l = NSAttributedString(string: label, attributes: [
        .font: NSFont.systemFont(ofSize: 26, weight: .medium),
        .foregroundColor: NSColor(calibratedRed: 0.45, green: 0.53, blue: 0.70, alpha: 1.0),
    ])
    let sz = l.size()
    l.draw(at: NSPoint(x: rect.midX - sz.width / 2, y: rect.minY - 44))
}
dashedBox(NSRect(x: 90, y: 220, width: 260, height: 300), "TurboDown.app")
dashedBox(NSRect(x: 970, y: 220, width: 260, height: 300), "Applications")

// 引导箭头（从 App 指向 Applications）
func arrowLine(_ from: NSPoint, _ to: NSPoint) {
    let p = NSBezierPath()
    p.move(to: from)
    p.line(to: to)
    p.lineWidth = 5
    p.lineCapStyle = .round
    NSColor(calibratedRed: 0.32, green: 0.40, blue: 0.58, alpha: 0.7).setStroke()
    p.stroke()
    // 箭头头部
    let dx = to.x - from.x, dy = to.y - from.y
    let len = sqrt(dx * dx + dy * dy)
    let ux = dx / len, uy = dy / len
    let headLen: CGFloat = 30
    let h1 = NSPoint(x: to.x - ux * headLen - uy * headLen * 0.6, y: to.y - uy * headLen + ux * headLen * 0.6)
    let h2 = NSPoint(x: to.x - ux * headLen + uy * headLen * 0.6, y: to.y - uy * headLen - ux * headLen * 0.6)
    let hp = NSBezierPath()
    hp.move(to: to); hp.line(to: h1); hp.move(to: to); hp.line(to: h2)
    hp.lineWidth = 5
    hp.lineCapStyle = .round
    hp.stroke()
}
arrowLine(NSPoint(x: 400, y: 380), NSPoint(x: 920, y: 380))

let tip = NSAttributedString(string: "将 TurboDown 拖入 Applications 文件夹完成安装", attributes: [
    .font: NSFont.systemFont(ofSize: 30, weight: .semibold),
    .foregroundColor: NSColor(calibratedRed: 0.80, green: 0.86, blue: 0.96, alpha: 1.0),
])
let tipSz = tip.size()
tip.draw(at: NSPoint(x: W / 2 - tipSz.width / 2, y: 300))

// ---------- 底部版本 ----------
let ver = NSAttributedString(string: "v\(version) · 双击即可使用", attributes: [
    .font: NSFont.systemFont(ofSize: 24, weight: .regular),
    .foregroundColor: NSColor(calibratedRed: 0.36, green: 0.42, blue: 0.56, alpha: 1.0),
])
ver.draw(at: NSPoint(x: W - ver.size().width - 60, y: 44))

image.unlockFocus()

// ---------- 输出 PNG ----------
guard let tiff = image.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let png = rep.representation(using: .png, properties: [:]) else {
    fputs("生成 PNG 失败\n", stderr)
    exit(1)
}
try! png.write(to: URL(fileURLWithPath: outPath))
print("背景图已生成: \(outPath)")
