import AppKit
import CoreGraphics

struct DisplayGeometry: Encodable {
    var x: CGFloat
    var y: CGFloat
    var width: CGFloat
    var height: CGFloat
    var widthMm: CGFloat
    var heightMm: CGFloat
    var scale: CGFloat
}

let displays = NSScreen.screens.compactMap { screen -> DisplayGeometry? in
    guard let id = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? UInt32,
          CGDisplayIsInMirrorSet(id) == 0 else { return nil }
    let rect = CGDisplayBounds(id)
    let millimeters = CGDisplayScreenSize(id)
    // Core Graphics returns an estimated 72 dpi size when physical dimensions are missing.
    let estimatedWidth = rect.width * 25.4 / 72
    let estimatedHeight = rect.height * 25.4 / 72
    guard millimeters.width > 0, millimeters.height > 0,
          abs(millimeters.width - estimatedWidth) > 0.5 ||
          abs(millimeters.height - estimatedHeight) > 0.5 else { return nil }
    return DisplayGeometry(
        x: rect.minX, y: rect.minY, width: rect.width, height: rect.height,
        widthMm: millimeters.width, heightMm: millimeters.height, scale: screen.backingScaleFactor
    )
}

let encoder = JSONEncoder()
encoder.outputFormatting = .sortedKeys
FileHandle.standardOutput.write(try encoder.encode(displays))
