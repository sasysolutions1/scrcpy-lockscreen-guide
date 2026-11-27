// scrcpy lock-screen guide, macOS overlay.
//
// A borderless, transparent, click-through window that sits on the scrcpy window and draws the lock-screen
// buttons. guide.py sends the layout as one JSON line per change on stdin:
//   {"kind":"pin","width":1080,"height":2400,"keys":[{"label":"1","x":146,"y":1022,"w":221,"h":221}, ...]}
// The scrcpy window is found with CGWindowListCopyWindowInfo by its owner (the "scrcpy" process) or by --title;
// window bounds need no Screen Recording permission (titles may, so --title is optional).
import AppKit
import Foundation

struct Key: Decodable { let label: String; let x: Double; let y: Double; let w: Double; let h: Double }
struct Layout: Decodable { let kind: String; let width: Double; let height: Double; let keys: [Key] }

final class GuideView: NSView {
    var layout: Layout?
    override var isFlipped: Bool { true }  // top-left origin, like Android

    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.set()
        dirtyRect.fill()
        guard let lay = layout, lay.kind != "none", lay.width > 0 else { return }
        let s = min(bounds.width / lay.width, bounds.height / lay.height)
        let ox = (bounds.width - lay.width * s) / 2, oy = (bounds.height - lay.height * s) / 2
        let yellow = NSColor(calibratedRed: 1, green: 0.83, blue: 0, alpha: 1)

        if lay.kind == "password", let k = lay.keys.first {
            let r = NSRect(x: ox + k.x * s, y: oy + k.y * s, width: k.w * s, height: k.h * s)
            yellow.setStroke()
            let p = NSBezierPath(rect: r); p.lineWidth = 3; p.stroke()
            label("Password: type it on your keyboard, then Return", at: NSPoint(x: bounds.midX, y: r.maxY + 24),
                  size: 15)
            return
        }
        for k in lay.keys {
            let cx = ox + (k.x + k.w / 2) * s, cy = oy + (k.y + k.h / 2) * s
            var r = max(8, min(k.w, k.h) * s * 0.45)
            if lay.kind == "pattern" { r = max(6, r * 0.35) }
            let circle = NSBezierPath(ovalIn: NSRect(x: cx - r, y: cy - r, width: 2 * r, height: 2 * r))
            circle.lineWidth = max(2, r / 12)
            yellow.setStroke()
            circle.stroke()
            if !k.label.isEmpty {
                label(k.label, at: NSPoint(x: cx, y: cy), size: r * (k.label.count == 1 ? 0.9 : 0.5))
            }
        }
    }

    private func label(_ text: String, at c: NSPoint, size: Double) {
        let font = NSFont.boldSystemFont(ofSize: max(9, size))
        let attrs: [NSAttributedString.Key: Any] = [
            .font: font,
            .foregroundColor: NSColor(calibratedRed: 1, green: 0.83, blue: 0, alpha: 1),
            .strokeColor: NSColor.black,
            .strokeWidth: -2.0,  // negative: fill and outline
        ]
        let str = NSAttributedString(string: text, attributes: attrs)
        let sz = str.size()
        str.draw(at: NSPoint(x: c.x - sz.width / 2, y: c.y - sz.height / 2))
    }
}

final class Overlay: NSObject, NSApplicationDelegate {
    let title: String?
    var window: NSWindow!
    let view = GuideView()
    var missing = 0

    init(title: String?) { self.title = title }

    func applicationDidFinishLaunching(_ n: Notification) {
        window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.ignoresMouseEvents = true                 // clicks go to scrcpy underneath
        window.level = .floating
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        window.contentView = view
        Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.follow() }
        Thread.detachNewThread { [weak self] in self?.readLayouts() }
        follow()
    }

    /// The scrcpy window's frame in Cocoa coordinates (origin bottom-left of the main screen).
    func scrcpyFrame() -> NSRect? {
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
                as? [[String: Any]] else { return nil }
        for w in list {
            let owner = w[kCGWindowOwnerName as String] as? String ?? ""
            let name = w[kCGWindowName as String] as? String ?? ""
            let layer = w[kCGWindowLayer as String] as? Int ?? 1
            guard layer == 0 else { continue }
            if let t = title { if name != t { continue } } else if owner.lowercased() != "scrcpy" { continue }
            guard let b = w[kCGWindowBounds as String] as? [String: Double],
                  let x = b["X"], let y = b["Y"], let wd = b["Width"], let ht = b["Height"], wd > 50 else { continue }
            // CG uses a top-left origin on the main display; Cocoa a bottom-left one.
            let mainH = NSScreen.screens.first?.frame.height ?? 0
            // Skip the title bar: scrcpy's video fills the content area below it.
            let titleBar = NSWindow.frameRect(forContentRect: NSRect(x: 0, y: 0, width: 100, height: 100),
                                              styleMask: [.titled]).height - 100
            return NSRect(x: x, y: mainH - (y + ht), width: wd, height: max(0, ht - titleBar))
        }
        return nil
    }

    func follow() {
        guard let f = scrcpyFrame() else {
            missing += 1
            window.orderOut(nil)
            if missing > 40 { NSApp.terminate(nil) }  // scrcpy gone for 10 s
            return
        }
        missing = 0
        if window.frame != f { window.setFrame(f, display: true) }
        window.orderFrontRegardless()
    }

    /// With LSG_DEBUG=/path/file.png set: prints where the scrcpy window was found and where the overlay is, and
    /// saves the overlay's drawing (on black) to that file. Needs no Screen Recording permission.
    func debugSnapshot() {
        guard let path = ProcessInfo.processInfo.environment["LSG_DEBUG"] else { return }
        let found = scrcpyFrame().map { NSStringFromRect($0) } ?? "not found"
        FileHandle.standardError.write("scrcpy content: \(found)  overlay: \(NSStringFromRect(window.frame))\n"
            .data(using: .utf8)!)
        let b = view.bounds
        guard b.width > 0, b.height > 0, let rep = view.bitmapImageRepForCachingDisplay(in: b) else { return }
        view.cacheDisplay(in: b, to: rep)
        let out = NSImage(size: b.size)
        out.lockFocus()
        NSColor.black.setFill()
        NSRect(origin: .zero, size: b.size).fill()
        rep.draw(in: NSRect(origin: .zero, size: b.size), from: .zero, operation: .sourceOver, fraction: 1,
                 respectFlipped: true, hints: nil)
        out.unlockFocus()
        if let tiff = out.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: path))
        }
    }

    func readLayouts() {
        while let line = readLine() {
            guard let data = line.data(using: .utf8),
                  let lay = try? JSONDecoder().decode(Layout.self, from: data) else { continue }
            DispatchQueue.main.async {
                self.view.layout = lay
                self.view.needsDisplay = true
                self.debugSnapshot()
            }
        }
        DispatchQueue.main.async { NSApp.terminate(nil) }  // guide.py stopped
    }
}

var title: String? = nil
let args = CommandLine.arguments
if let i = args.firstIndex(of: "--title"), i + 1 < args.count { title = args[i + 1] }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)  // no Dock icon, never steals focus
let delegate = Overlay(title: title)
app.delegate = delegate
app.run()
