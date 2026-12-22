#!/usr/bin/env bash
# desktop/icon/icon.svg 에서 앱·DMG 아이콘(desktop/icon/icon.icns)을 다시 만든다. macOS 전용(swift, iconutil).
set -euo pipefail
cd "$(dirname "$0")/../desktop/icon"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
set="$work/icon.iconset"
mkdir "$set"
cat > "$work/render.swift" <<'SWIFT'
import AppKit
let a = CommandLine.arguments
let size = Int(a[3])!
guard let image = NSImage(contentsOf: URL(fileURLWithPath: a[1])) else { fatalError("svg를 읽지 못했다") }
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                           hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
rep.size = NSSize(width: size, height: size)
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
image.draw(in: NSRect(x: 0, y: 0, width: size, height: size), from: .zero, operation: .copy, fraction: 1)
NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: a[2]))
SWIFT
for size in 16 32 128 256 512; do
  swift "$work/render.swift" icon.svg "$set/icon_${size}x${size}.png" "$size"
  swift "$work/render.swift" icon.svg "$set/icon_${size}x${size}@2x.png" "$((size * 2))"
done
iconutil -c icns "$set" -o icon.icns
echo "build-icon: desktop/icon/icon.icns"
