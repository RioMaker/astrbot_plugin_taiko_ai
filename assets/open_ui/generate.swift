// SPDX-License-Identifier: GPL-3.0-only
// Derived from OurTaikoPlay by OurTaiko (based on YataiDON by Yono and contributors).
// Upstream 433179a681286d4b55deee01ee8177a4b70b57bb. See NOTICE.md and COPYING.
// Modified 2026-12-30 for 太鼓 AI 演奏. Redrew the shapes at HUD sizes, changed
// colours and geometry, and composed separate sprites for the direct renderer.
// No external textures, fonts or game installation required.
// macOS: swift assets/open_ui/generate.swift assets/open_ui

import AppKit
import CoreGraphics
import Foundation

let out = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)

// Drawing primitives and multiplayer ornaments from Documentation/multi-art.swift.
func rgb(_ hex: UInt32, _ a: CGFloat = 1) -> CGColor {
  CGColor(
    srgbRed: CGFloat((hex >> 16) & 255) / 255, green: CGFloat((hex >> 8) & 255) / 255,
    blue: CGFloat(hex & 255) / 255, alpha: a)
}
let black = rgb(0x211626)
let white = rgb(0xffffff)

// A canvas with the origin at the top left, like the game's skin coordinates.
func draw(_ name: String, _ w: Int, _ h: Int, _ body: (CGContext) -> Void) {
  let space = CGColorSpace(name: CGColorSpace.sRGB)!
  let c = CGContext(
    data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: space,
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
  c.translateBy(x: 0, y: CGFloat(h))
  c.scaleBy(x: 1, y: -1)
  c.setAllowsAntialiasing(true)
  c.interpolationQuality = .high
  body(c)
  let rep = NSBitmapImageRep(cgImage: c.makeImage()!)
  try! rep.representation(using: .png, properties: [:])!.write(to: out.appendingPathComponent(name))
}

func rr(_ r: CGRect, _ radius: CGFloat) -> CGPath {
  CGPath(
    roundedRect: r, cornerWidth: min(radius, r.width / 2), cornerHeight: min(radius, r.height / 2),
    transform: nil)
}
func fill(_ c: CGContext, _ p: CGPath, _ color: CGColor) {
  c.addPath(p)
  c.setFillColor(color)
  c.fillPath()
}
func stroke(_ c: CGContext, _ p: CGPath, _ color: CGColor, _ width: CGFloat) {
  c.addPath(p)
  c.setStrokeColor(color)
  c.setLineWidth(width)
  c.setLineJoin(.round)
  c.setLineCap(.round)
  c.strokePath()
}
func gradient(_ c: CGContext, _ p: CGPath, _ colors: [CGColor], _ from: CGPoint, _ to: CGPoint) {
  c.saveGState()
  c.addPath(p)
  c.clip()
  let g = CGGradient(
    colorsSpace: CGColorSpace(name: CGColorSpace.sRGB)!, colors: colors as CFArray, locations: nil)!
  c.drawLinearGradient(
    g, start: from, end: to, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
  c.restoreGState()
}
func circle(_ x: CGFloat, _ y: CGFloat, _ r: CGFloat) -> CGPath {
  CGPath(ellipseIn: CGRect(x: x - r, y: y - r, width: r * 2, height: r * 2), transform: nil)
}
func poly(_ pts: [(CGFloat, CGFloat)]) -> CGPath {
  let p = CGMutablePath()
  p.move(to: CGPoint(x: pts[0].0, y: pts[0].1))
  for q in pts.dropFirst() { p.addLine(to: CGPoint(x: q.0, y: q.1)) }
  p.closeSubpath()
  return p
}
// The skin's plate look: a black outline, a flat colour, a light edge on top and a dark one below.
func plate(_ c: CGContext, _ r: CGRect, radius: CGFloat, color: UInt32, outline: CGFloat) {
  fill(c, rr(r, radius), black)
  let inner = r.insetBy(dx: outline, dy: outline)
  fill(c, rr(inner, radius - outline), rgb(color))
  c.saveGState()
  c.addPath(rr(inner, radius - outline))
  c.clip()
  c.setFillColor(rgb(0xffffff, 0.55))
  c.fill(CGRect(x: inner.minX, y: inner.minY, width: inner.width, height: 4))
  c.setFillColor(rgb(0x000000, 0.28))
  c.fill(CGRect(x: inner.minX, y: inner.maxY - 5, width: inner.width, height: 5))
  c.restoreGState()
}

// The stat panel is translucent so the header still shows through.
draw("judges.png", 188, 174) { c in
  let rect = CGRect(x: 1, y: 1, width: 186, height: 172)
  fill(c, rr(rect, 20), rgb(0xea552e, 0.78))
  stroke(c, rr(rect.insetBy(dx: 2, dy: 2), 18), rgb(0xffc64e), 4)
  for row in 0..<5 {
    let chip = CGRect(x: 6, y: 9 + 32 * row, width: row == 0 ? 76 : 92, height: 28)
    fill(c, rr(chip, 14), rgb(0xffd3bb, 0.86))
  }
}
draw("roll.png", 192, 134) { c in
  plate(c, CGRect(x: 0, y: 0, width: 192, height: 134), radius: 34, color: 0xfff4d9, outline: 6)
  fill(c, rr(CGRect(x: 12, y: 12, width: 168, height: 48), 21), rgb(0xff9b30))
}

// Combo ribbon. The longer centre holds up to five digits and the label.
draw("combo.png", 200, 66) { c in
  for side in 0...1 {
    c.saveGState()
    if side == 1 {
      c.translateBy(x: 200, y: 0)
      c.scaleBy(x: -1, y: 1)
    }
    fill(c, poly([(0, 15), (46, 15), (46, 64), (0, 64), (14, 39)]), black)
    fill(c, poly([(6, 19), (42, 19), (42, 60), (6, 60), (18, 39)]), rgb(0xee3b2b))
    fill(c, poly([(20, 52), (42, 52), (42, 60)]), rgb(0x982027))
    c.restoreGState()
  }
  plate(c, CGRect(x: 19, y: 1, width: 162, height: 54), radius: 11, color: 0xffaf1d, outline: 4)
}

// Result speech bubble, with the tail on the left of the text.
draw("bubble.png", 536, 296) { c in
  let body = CGRect(x: 62, y: 8, width: 458, height: 278)
  let tail = poly([(10, 196), (100, 124), (100, 207)])
  fill(c, rr(body, 80), black)
  stroke(c, tail, black, 14)
  fill(c, rr(body.insetBy(dx: 8, dy: 8), 72), white)
  fill(c, tail, white)
  let inner = rr(body.insetBy(dx: 16, dy: 16), 64)
  gradient(c, inner, [rgb(0xfff1dc), rgb(0xffcd92)], CGPoint(x: 0, y: 25), CGPoint(x: 0, y: 270))
  stroke(c, inner, rgb(0xffb064), 4)
}

func crown(_ c: CGContext, _ box: CGRect, _ colors: [CGColor], jewels: CGColor) {
  let x = box.minX
  let y = box.minY
  let w = box.width
  let h = box.height
  let shape = poly([
    (x, y + h * 0.28), (x + w * 0.26, y + h * 0.58), (x + w * 0.5, y + h * 0.08),
    (x + w * 0.74, y + h * 0.58),
    (x + w, y + h * 0.28), (x + w * 0.88, y + h * 0.95), (x + w * 0.12, y + h * 0.95),
  ])
  stroke(c, shape, black, 10)
  fill(c, shape, black)
  gradient(c, shape, colors, CGPoint(x: x, y: y), CGPoint(x: x + w, y: y + h))
  c.saveGState()
  c.addPath(shape)
  c.clip()
  c.setFillColor(rgb(0xffffff, 0.45))
  c.fill(CGRect(x: x, y: y + h * 0.72, width: w, height: h * 0.07))
  c.restoreGState()
  for (px, py) in [(x, y + h * 0.28), (x + w * 0.5, y + h * 0.08), (x + w, y + h * 0.28)] {
    fill(c, circle(px, py, w * 0.085), black)
    fill(c, circle(px, py, w * 0.05), jewels)
  }
}
let medals: [(String, [UInt32], CGColor)] = [
  ("clear", [0xf4f6fa, 0x9aa7b8], rgb(0x6fd3ff)),
  ("fc", [0xfff07a, 0xff9d00], rgb(0xff3d3d)),
  ("dfc", [0xff5f8f, 0xffd34d, 0x61e88a, 0x4fc3ff, 0xb47bff], white),
]
for (name, colours, jewel) in medals {
  draw("crown_\(name).png", 144, 120) { c in
    crown(c, CGRect(x: 15, y: 8, width: 114, height: 100), colours.map { rgb($0) }, jewels: jewel)
    fill(c, poly([(72, 52), (81, 64), (72, 76), (63, 64)]), jewel)
  }
}

// Front drum with a wide playing surface and narrow rim. Faces are drawn by the plugin.
func drum(_ c: CGContext, _ x: CGFloat, _ y: CGFloat, _ s: CGFloat, face: UInt32, rim: UInt32) {
  fill(c, circle(x, y, 50 * s), black)
  fill(c, circle(x, y, 44 * s), rgb(rim))
  fill(c, circle(x, y, 39 * s), black)
  fill(c, circle(x, y, 37.5 * s), rgb(face))
  c.saveGState()
  c.addPath(circle(x, y, 37.5 * s))
  c.clip()
  c.setFillColor(rgb(0xffffff, 0.11))
  c.fillEllipse(in: CGRect(x: x - 34 * s, y: y - 44 * s, width: 60 * s, height: 44 * s))
  c.restoreGState()
}
for (name, colour) in [
  ("red", 0xff5034), ("blue", 0x62dbdf), ("roll", 0xffd346), ("balloon", 0xff9c52),
] {
  draw("note_\(name).png", 240, 240) { c in
    drum(c, 120, 120, 2.30, face: UInt32(colour), rim: 0xfff8e4)
  }
}

// The room's lanterns in an individual tile, positioned by the festival renderer.
draw("lantern.png", 64, 96) { c in
  let body = CGRect(x: 2, y: 11, width: 60, height: 74)
  fill(c, rr(body, 28), black)
  let inner = rr(body.insetBy(dx: 4, dy: 4), 24)
  gradient(
    c, inner, [rgb(0xff4126), rgb(0xff9653), rgb(0xf1311d)],
    CGPoint(x: 32, y: 16), CGPoint(x: 32, y: 80))
  for y in stride(from: 26, through: 70, by: 11) {
    fill(c, rr(CGRect(x: 9, y: y, width: 46, height: 2), 1), rgb(0xc71b19, 0.52))
  }
  fill(c, rr(CGRect(x: 15, y: 23, width: 9, height: 41), 5), rgb(0xfff4d9, 0.78))
  for y in [3, 81] { fill(c, rr(CGRect(x: 16, y: y, width: 32, height: 12), 4), black) }
}

// Wisp path from Documentation/ghost-art.swift, in the warm colours of Go-Go time.
func wisp(_ c: CGContext, _ x: CGFloat, _ y: CGFloat, _ s: CGFloat) {
  let p = CGMutablePath()
  p.move(to: CGPoint(x: x + 6 * s, y: y - 30 * s))
  p.addCurve(
    to: CGPoint(x: x + 20 * s, y: y + 8 * s), control1: CGPoint(x: x - 6 * s, y: y - 14 * s),
    control2: CGPoint(x: x + 24 * s, y: y - 8 * s))
  p.addArc(
    center: CGPoint(x: x, y: y + 8 * s), radius: 20 * s, startAngle: 0, endAngle: .pi,
    clockwise: false)
  p.addCurve(
    to: CGPoint(x: x + 6 * s, y: y - 30 * s), control1: CGPoint(x: x - 22 * s, y: y - 12 * s),
    control2: CGPoint(x: x - 2 * s, y: y - 12 * s))
  p.closeSubpath()
  stroke(c, p, rgb(0xc62312), 6 * s)
  gradient(
    c, p, [rgb(0xffef60), rgb(0xff7022)], CGPoint(x: x, y: y + 20 * s), CGPoint(x: x, y: y - 30 * s)
  )
  fill(c, circle(x, y + 10 * s, 9 * s), rgb(0xffffff, 0.85))
}
draw("fire.png", 50, 66) { c in
  wisp(c, 25, 33, 1)
}

// The original judge row's symbols from Tools/judge_counter_glyphs.swift.
let outline: CGFloat = 5
let ink = black
let body = white

// Draws `shape` twice, grown by the outline in black and then in white, into a width × 64 image
// with y down, and writes it cropped to the columns that have ink.
func render(_ file: String, width: Int, _ shape: (CGContext, CGFloat, CGColor) -> Void) {
  let context = CGContext(
    data: nil, width: width, height: 64, bitsPerComponent: 8, bytesPerRow: 0,
    space: CGColorSpace(name: CGColorSpace.sRGB)!,
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
  context.translateBy(x: 0, y: 64)
  context.scaleBy(x: 1, y: -1)
  context.setLineCap(.round)
  shape(context, outline, ink)
  shape(context, 0, body)
  let image = context.makeImage()!
  let rep = NSBitmapImageRep(cgImage: image)
  var left = width
  var right = -1
  for x in 0..<width {
    for y in 0..<64 where rep.colorAt(x: x, y: y)!.alphaComponent > 0 {
      left = min(left, x)
      right = max(right, x)
    }
  }
  let cropped = NSBitmapImageRep(
    cgImage: image.cropping(to: CGRect(x: left, y: 0, width: right - left + 1, height: 64))!)
  try! cropped.representation(using: .png, properties: [:])!.write(
    to: out.appendingPathComponent(file))
}

func disc(
  _ context: CGContext, _ x: CGFloat, _ y: CGFloat, _ radius: CGFloat, _ grow: CGFloat,
  _ color: CGColor
) {
  let r = radius + grow
  context.setFillColor(color)
  context.fillEllipse(in: CGRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r))
}

// The point: an 11 px disc whose outline rests on the baseline.
render("rate_dot.png", width: 32) { context, grow, color in
  disc(context, 16, 53 - outline - 5.5, 5.5, grow, color)
}

// The percent sign: a slash between two rings, the rings' holes black like the digit 0's.
render("rate_percent.png", width: 56) { context, grow, color in
  context.setStrokeColor(color)
  context.setLineWidth(6 + 2 * grow)
  context.move(to: CGPoint(x: 39, y: 16))
  context.addLine(to: CGPoint(x: 17, y: 47))
  context.strokePath()
  disc(context, 17, 20, 6.5, grow, color)
  disc(context, 39, 43, 6.5, grow, color)
  if grow == 0 {
    disc(context, 17, 20, 2.6, 0, ink)
    disc(context, 39, 43, 2.6, 0, ink)
  }
}
