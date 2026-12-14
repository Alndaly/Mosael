import Foundation
import CoreGraphics
import ApplicationServices
import AppKit
import ImageIO
import Vision

// ADR 0081: macOS 只读观察(P1)与受控桌面动作(P2)。
// 动作必须经 AX 权限;受保护应用与令牌校验在驱动层完成,这里只执行已验证的坐标与动作。
//
// ADR 0123 P3:能在后台做的走 AX 原生动作(`ax-act`:按下、写值、插入文字、选菜单),不激活目标、不动指针;
// 做不到的由上层显式「接管」—— `front` 记下当时的前台与指针,`perform` 激活目标发 CGEvent,`restore` 还回去。

struct WindowJSON {
    static func write(_ value: Any) {
        guard let data = try? JSONSerialization.data(withJSONObject: value),
              let text = String(data: data, encoding: .utf8) else {
            FileHandle.standardError.write(Data("json encoding failed\n".utf8))
            exit(2)
        }
        print(text)
    }
}

/// 所有空间里的窗口(不只是当前空间):全屏的应用把别的窗口挤到另一个空间时，它们照样看得见、拍得到。
/// `onscreen` 说它在不在当前空间(最小化的也是 false)。
func listWindows() -> [[String: Any]] {
    let options: CGWindowListOption = [.optionAll, .excludeDesktopElements]
    guard let raw = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
        return []
    }
    var result: [[String: Any]] = []
    for item in raw {
        guard let number = item[kCGWindowNumber as String] as? NSNumber else { continue }
        let bounds = item[kCGWindowBounds as String] as? [String: NSNumber] ?? [:]
        result.append([
            "id": number.uint32Value,
            "owner": item[kCGWindowOwnerName as String] as? String ?? "",
            "pid": (item[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? 0,
            "title": item[kCGWindowName as String] as? String ?? "",
            "x": bounds["X"]?.doubleValue ?? 0,
            "y": bounds["Y"]?.doubleValue ?? 0,
            "width": bounds["Width"]?.doubleValue ?? 0,
            "height": bounds["Height"]?.doubleValue ?? 0,
            "layer": (item[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0,
            "alpha": (item[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1,
            "onscreen": (item[kCGWindowIsOnscreen as String] as? NSNumber)?.boolValue ?? false,
        ])
    }
    return result
}


func stringAttribute(_ element: AXUIElement, _ name: String) -> String {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else { return "" }
    return value as? String ?? ""
}

func frameAttributes(_ element: AXUIElement) -> [String: Double] {
    var frame: [String: Double] = [:]
    var position: CFTypeRef?
    if AXUIElementCopyAttributeValue(element, kAXPositionAttribute as CFString, &position) == .success, let value = position {
        var point = CGPoint.zero
        if AXValueGetValue(value as! AXValue, .cgPoint, &point) {
            frame["x"] = point.x
            frame["y"] = point.y
        }
    }
    var size: CFTypeRef?
    if AXUIElementCopyAttributeValue(element, kAXSizeAttribute as CFString, &size) == .success, let value = size {
        var sizeValue = CGSize.zero
        if AXValueGetValue(value as! AXValue, .cgSize, &sizeValue) {
            frame["width"] = sizeValue.width
            frame["height"] = sizeValue.height
        }
    }
    return frame
}

func boolAttribute(_ element: AXUIElement, _ name: String) -> Bool? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else { return nil }
    return (value as? NSNumber)?.boolValue
}

func isSettable(_ element: AXUIElement, _ name: String) -> Bool {
    var settable: DarwinBoolean = false
    return AXUIElementIsAttributeSettable(element, name as CFString, &settable) == .success && settable.boolValue
}

func actionNames(_ element: AXUIElement) -> [String] {
    var names: CFArray?
    guard AXUIElementCopyActionNames(element, &names) == .success, let list = names as? [String] else { return [] }
    return list
}

func children(_ element: AXUIElement) -> [AXUIElement] {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, kAXChildrenAttribute as CFString, &value) == .success,
          let list = value as? [AXUIElement] else { return [] }
    return list
}

/// 每个节点除了角色、标题、值、框,还报它**能被怎么动**:有没有 AXPress、值能不能写、能不能在光标处插字。
/// 上层据此挑投递方式(ADR 0123 P3),不按应用名特判。
func accessibilityTree(_ pid: Int32) -> [String: Any] {
    let application = AXUIElementCreateApplication(pid)
    var elements: [[String: Any]] = []
    //: 广度优先、最多 400 个:先收浅层的结构(工具栏、搜索框、正文区),深处的列表细节排在后面 ——
    //: 深度优先会先把侧边栏和长列表走到底，备忘录的正文和搜索框就被上限挤掉了。
    var queue: [(element: AXUIElement, path: [Int])] = [(application, [0])]
    var next = 0
    while next < queue.count && elements.count < 400 {
        let (element, path) = queue[next]
        next += 1
        //: 菜单栏不进树:一个应用的菜单动辄几百项;选菜单走 `menu` 步骤。跳过它不影响路径 —— 路径按全部子元素编号。
        if stringAttribute(element, kAXRoleAttribute) == (kAXMenuBarRole as String) { continue }
        var node: [String: Any] = [
            "path": path.map(String.init).joined(separator: "."),
            "role": stringAttribute(element, kAXRoleAttribute),
            "title": stringAttribute(element, kAXTitleAttribute),
        ]
        let subrole = stringAttribute(element, kAXSubroleAttribute)
        if !subrole.isEmpty { node["subrole"] = subrole }
        let value = stringAttribute(element, kAXValueAttribute)
        if !value.isEmpty { node["value"] = String(value.prefix(500)) }
        let identifier = stringAttribute(element, kAXIdentifierAttribute)
        if !identifier.isEmpty { node["identifier"] = String(identifier.prefix(200)) }
        let frame = frameAttributes(element)
        if !frame.isEmpty { node["frame"] = frame }
        if actionNames(element).contains(kAXPressAction as String) { node["press"] = true }
        if isSettable(element, kAXValueAttribute) { node["settable"] = true }
        if isSettable(element, kAXSelectedTextAttribute) { node["insertable"] = true }
        if boolAttribute(element, kAXFocusedAttribute) == true { node["focused"] = true }
        elements.append(node)
        if path.count > 12 { continue }
        for (childIndex, child) in children(element).prefix(80).enumerated() {
            queue.append((child, path + [childIndex]))
        }
    }
    var rootChildren: CFTypeRef?
    let result = AXUIElementCopyAttributeValue(application, kAXChildrenAttribute as CFString, &rootChildren)
    if result != .success {
        return ["error": ["code": result.rawValue, "message": "AXUIElementCopyAttributeValue failed: \(result)"]]
    }
    return ["elements": elements]
}

// ---------------------------------------------------------------- AX 原生动作(后台,ADR 0123 P3)

struct ToolError: Error {
    let code: String
    let message: String
}

/// 按路径(`0.3.1`:应用 → 第 3 个孩子 → 第 1 个孩子)找回一个元素,再核对它还是不是上层认的那一个
/// (角色、标题、AXIdentifier)。对不上就拒 —— 按一个已经换了内容的元素按下去,比报错更糟。
func element(pid: Int32, path: String, expected: [String: Any]) throws -> AXUIElement {
    let parts = path.split(separator: ".").compactMap { Int($0) }
    guard parts.first == 0 else { throw ToolError(code: "ax_bad_path", message: "element path must start at 0") }
    var current = AXUIElementCreateApplication(pid)
    for index in parts.dropFirst() {
        let list = children(current)
        guard index >= 0, index < list.count else {
            throw ToolError(code: "ax_stale_element", message: "That element disappeared; observe again.")
        }
        current = list[index]
    }
    for (attribute, key) in [(kAXRoleAttribute, "role"), (kAXTitleAttribute, "title"), (kAXIdentifierAttribute, "identifier")] {
        let want = expected[key] as? String ?? ""
        if stringAttribute(current, attribute as String) != want {
            throw ToolError(code: "ax_stale_element", message: "That element changed since the frame; observe again.")
        }
    }
    return current
}

func axCheck(_ result: AXError, _ what: String) throws {
    guard result == .success else {
        throw ToolError(code: "ax_failed", message: "\(what) was refused by the app (AXError \(result.rawValue)).")
    }
}

func pressElement(_ target: AXUIElement) throws {
    if boolAttribute(target, kAXEnabledAttribute as String) == false {
        throw ToolError(code: "ax_disabled", message: "That control is disabled.")
    }
    try axCheck(AXUIElementPerformAction(target, kAXPressAction as CFString), "Pressing it")
}

/// 打字的节奏(上层 `typingCadence.cjs` 算好):依次送出 `text`,送完停 `delayMs`。
struct Stroke {
    let text: String
    let delay: TimeInterval
}

func strokes(_ request: [String: Any]) throws -> [Stroke] {
    let list = (request["typing"] as? [[String: Any]] ?? []).compactMap { item -> Stroke? in
        guard let text = item["text"] as? String, !text.isEmpty else { return nil }
        return Stroke(text: text, delay: ((item["delayMs"] as? NSNumber)?.doubleValue ?? 0) / 1000)
    }
    if list.isEmpty {
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "typing is required"])
    }
    return list
}

/// 整格替换。原来是数(滑块、步进器)就按数一次写好;否则像人打字那样一下一下写(每一下写到这里为止的前缀),
/// 写完读回来核对。
func setValue(_ target: AXUIElement, _ typed: [Stroke]) throws -> String {
    let text = typed.map(\.text).joined()
    var current: CFTypeRef?
    AXUIElementCopyAttributeValue(target, kAXValueAttribute as CFString, &current)
    if current is NSNumber {
        guard let number = Double(text) else {
            throw ToolError(code: "ax_bad_value", message: "That control holds a number; \"\(text)\" is not one.")
        }
        try axCheck(AXUIElementSetAttributeValue(target, kAXValueAttribute as CFString, NSNumber(value: number)), "Setting its value")
        return stringAttribute(target, kAXValueAttribute as String)
    }
    var prefix = ""
    for stroke in typed {
        prefix += stroke.text
        try axCheck(AXUIElementSetAttributeValue(target, kAXValueAttribute as CFString, prefix as CFString), "Setting its value")
        if stroke.delay > 0 { Thread.sleep(forTimeInterval: stroke.delay) }
    }
    return stringAttribute(target, kAXValueAttribute as String)
}

/// 在光标处一下一下插字:先让它成为窗口里的焦点,再写 AXSelectedText(替换选区 = 插在光标处)。
/// 第一下写完比一次 AXValue —— 有的控件接了调用却什么也没做,这时算没成(一个字都没进去),上层退到接管。
func insertText(_ target: AXUIElement, _ typed: [Stroke]) throws {
    AXUIElementSetAttributeValue(target, kAXFocusedAttribute as CFString, kCFBooleanTrue)
    let before = stringAttribute(target, kAXValueAttribute as String)
    for (index, stroke) in typed.enumerated() {
        try axCheck(AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, stroke.text as CFString), "Inserting text")
        if index == 0 && stringAttribute(target, kAXValueAttribute as String) == before {
            throw ToolError(code: "ax_no_effect", message: "The field accepted the text but did not change.")
        }
        if stroke.delay > 0 { Thread.sleep(forTimeInterval: stroke.delay) }
    }
}

func menuTitle(_ text: String) -> String {
    text.replacingOccurrences(of: "…", with: "...").trimmingCharacters(in: .whitespaces).lowercased()
}

/// 按标题逐级走应用的菜单栏(菜单不用真的展开,AX 里一直在),最后一项 AXPress。
func pickMenu(pid: Int32, path: [String]) throws -> [String] {
    var menuBar: CFTypeRef?
    try axCheck(AXUIElementCopyAttributeValue(AXUIElementCreateApplication(pid), kAXMenuBarAttribute as CFString, &menuBar), "Reading the menu bar")
    var level = children(menuBar as! AXUIElement)
    var walked: [String] = []
    for (depth, title) in path.enumerated() {
        guard let item = level.first(where: { menuTitle(stringAttribute($0, kAXTitleAttribute as String)) == menuTitle(title) }) else {
            let offered = level.map { stringAttribute($0, kAXTitleAttribute as String) }.filter { !$0.isEmpty }.prefix(30)
            throw ToolError(code: "ax_menu_not_found", message: "No menu item \"\(title)\" after \(walked); found: \(offered.joined(separator: ", ")).")
        }
        walked.append(stringAttribute(item, kAXTitleAttribute as String))
        if depth == path.count - 1 {
            try pressElement(item)
        } else {
            // 菜单栏项 / 子菜单项的孩子是一个 AXMenu,下一级在它里面。
            level = children(item).flatMap { children($0) }
        }
    }
    return walked
}

func axAct(_ request: [String: Any]) throws -> [String: Any] {
    guard let pid = (request["pid"] as? NSNumber)?.int32Value, let action = request["action"] as? String else {
        throw ToolError(code: "ax_bad_request", message: "ax-act needs pid and action")
    }
    //: `activate`:先把应用切到前台再做(接管)。菜单项在应用不在前台时常是灰的 —— 它们作用于应用的主窗口。
    if (request["activate"] as? Bool) == true {
        do { try activate(pid) } catch {
            throw ToolError(code: "activate_failed", message: "Could not bring the app forward: \(error.localizedDescription)")
        }
    }
    if action == "menu" {
        let path = request["path"] as? [String] ?? []
        guard !path.isEmpty else { throw ToolError(code: "ax_bad_request", message: "menu needs a path") }
        //: 刚切到前台时，应用要处理完激活事件才刷新菜单项的可用状态:灰着就转着 run loop 再试，最多 1 秒。
        let tries = (request["activate"] as? Bool) == true ? 20 : 1
        for attempt in 1...tries {
            do {
                return ["ok": true, "via": "ax", "menu": try pickMenu(pid: pid, path: path)]
            } catch let error as ToolError where error.code == "ax_disabled" && attempt < tries {
                RunLoop.current.run(until: Date().addingTimeInterval(0.05))
            }
        }
    }
    let target = try element(pid: pid, path: request["path"] as? String ?? "", expected: request["expected"] as? [String: Any] ?? [:])
    switch action {
    case "press":
        try pressElement(target)
        return ["ok": true, "via": "ax"]
    case "set_value":
        return ["ok": true, "via": "ax", "value": try setValue(target, try strokes(request))]
    case "insert_text":
        try insertText(target, try strokes(request))
        return ["ok": true, "via": "ax"]
    default:
        throw ToolError(code: "ax_bad_request", message: "unknown ax action: \(action)")
    }
}

// ---------------------------------------------------------------- 接管与还原(ADR 0123 P3)

/// 接管之前的样子:哪个应用在前台、指针在哪。
func frontState() -> [String: Any] {
    let location = CGEvent(source: nil)?.location ?? .zero
    return [
        "pid": NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0,
        "x": location.x,
        "y": location.y,
    ]
}

/// 还回去:指针放回原处,原来的前台应用重新激活。哪一样做不到都不算失败(那个应用可能已经退了)。
func restoreState(_ request: [String: Any]) -> [String: Any] {
    if let x = (request["x"] as? NSNumber)?.doubleValue, let y = (request["y"] as? NSNumber)?.doubleValue {
        CGWarpMouseCursorPosition(CGPoint(x: x, y: y))
        CGAssociateMouseAndMouseCursorPosition(1)
    }
    var activated = false
    if let pid = (request["pid"] as? NSNumber)?.int32Value, pid > 0 {
        activated = bringToFront(pid)
    }
    return ["ok": true, "activated": activated]
}

/// 把一个应用切到前台，并等到它**真的**在前台。以实际结果为准，不信任返回值。
/// macOS 14 起激活是协商式的：不在前台的进程调 `NSRunningApplication.activate`、设 `AXFrontmost`,
/// 常被系统忽略(还照样回 true)。所以先试这两条快路，不行再走 LaunchServices(`openApplication`)——
/// 对已在运行的应用就是「激活」,和用户在程序坞里点它是同一条路，系统会照办。
func bringToFront(_ pid: Int32) -> Bool {
    func isFront() -> Bool { NSWorkspace.shared.frontmostApplication?.processIdentifier == pid }
    //: 等的时候要转 run loop:`frontmostApplication` 靠通知更新，命令行里干睡(Thread.sleep)它永远是旧值。
    func waitFront(_ seconds: Double) -> Bool {
        for _ in 0..<Int(seconds / 0.05) {
            if isFront() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        }
        return isFront()
    }
    if isFront() { return true }
    guard let app = NSRunningApplication(processIdentifier: pid) else { return false }
    AXUIElementSetAttributeValue(AXUIElementCreateApplication(pid), kAXFrontmostAttribute as CFString, kCFBooleanTrue)
    app.activate(options: [.activateAllWindows])
    if waitFront(0.5) { return true }
    guard let bundle = app.bundleURL else { return false }
    let configuration = NSWorkspace.OpenConfiguration()
    configuration.activates = true
    let opened = DispatchSemaphore(value: 0)
    NSWorkspace.shared.openApplication(at: bundle, configuration: configuration) { _, _ in opened.signal() }
    _ = opened.wait(timeout: .now() + 3)
    return waitFront(2)
}

/// OCR 一张截图。每行带它在**这张图**里的像素框(左上为原点),所以和截图绑定的点击坐标是同一个坐标系
/// —— 看不见图的模型也能按文字的位置点(ADR 0123)。识别语言跟系统偏好走、再加上中英文,
/// 不设的话 Vision 只按英文认，中文界面基本不可读。
func ocrImage(_ encoded: String) -> [String: Any] {
    guard let data = Data(base64Encoded: encoded),
          let source = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        return ["error": ["message": "OCR input is not a readable image"]]
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.automaticallyDetectsLanguage = true
    let supported = (try? request.supportedRecognitionLanguages()) ?? []
    var wanted: [String] = []
    for language in Locale.preferredLanguages + ["zh-Hans", "zh-Hant", "en-US"] {
        if let match = supported.first(where: { language.hasPrefix($0) || $0.hasPrefix(language) }), !wanted.contains(match) {
            wanted.append(match)
        }
    }
    if !wanted.isEmpty { request.recognitionLanguages = wanted }
    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    do {
        try handler.perform([request])
        let observations = (request.results ?? []).sorted { a, b in
            if abs(a.boundingBox.midY - b.boundingBox.midY) > 0.01 {
                return a.boundingBox.midY > b.boundingBox.midY
            }
            return a.boundingBox.minX < b.boundingBox.minX
        }
        let width = Double(image.width)
        let height = Double(image.height)
        let lines: [[String: Any]] = observations.compactMap { observation in
            guard let candidate = observation.topCandidates(1).first else { return nil }
            // Vision 的框是归一化、左下为原点;换成这张图的像素、左上为原点。
            let box = observation.boundingBox
            return [
                "text": candidate.string,
                "confidence": Double(candidate.confidence),
                "x": Int((box.minX * width).rounded()),
                "y": Int(((1 - box.maxY) * height).rounded()),
                "width": Int((box.width * width).rounded()),
                "height": Int((box.height * height).rounded()),
            ]
        }
        let text = lines.compactMap { $0["text"] as? String }.joined(separator: "\n")
        return ["text": text, "lines": lines, "width": Int(width), "height": Int(height)]
    } catch {
        return ["error": ["message": "OCR failed: \(error)"]]
    }
}

func permissionStatus() -> [String: Bool] {
    return [
        "accessibility": AXIsProcessTrusted(),
        "screen": CGPreflightScreenCaptureAccess(),
    ]
}

/// 只有用户点了「向系统申请」才走到这里;状态查询绝不触发系统弹窗。
func requestPermission(_ kind: String) -> Bool {
    switch kind {
    case "accessibility":
        let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        return AXIsProcessTrustedWithOptions(options)
    case "screen":
        return CGRequestScreenCaptureAccess()
    default:
        FileHandle.standardError.write(Data("unknown permission: \(kind)\n".utf8))
        exit(2)
    }
}

func mouseEventTypes(_ button: CGMouseButton) -> (down: CGEventType, up: CGEventType) {
    switch button {
    case .right: return (.rightMouseDown, .rightMouseUp)
    case .center: return (.otherMouseDown, .otherMouseUp)
    default: return (.leftMouseDown, .leftMouseUp)
    }
}

func mouseButton(_ name: String) -> CGMouseButton {
    switch name.lowercased() {
    case "right": return .right
    case "middle": return .center
    default: return .left
    }
}

func modifierFlags(_ modifiers: [String]) throws -> CGEventFlags {
    var flags: CGEventFlags = []
    for modifier in modifiers {
        switch modifier.lowercased() {
        case "cmd", "meta": flags.insert(.maskCommand)
        case "ctrl": flags.insert(.maskControl)
        case "alt": flags.insert(.maskAlternate)
        case "shift": flags.insert(.maskShift)
        default:
            throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "unsupported modifier: \(modifier)"])
        }
    }
    return flags
}

func postClick(_ point: CGPoint, button: CGMouseButton, count: Int, modifiers: [String] = []) {
    let types = mouseEventTypes(button)
    let flags = (try? modifierFlags(modifiers)) ?? []
    for click in 1...max(1, count) {
        if let down = CGEvent(mouseEventSource: nil, mouseType: types.down, mouseCursorPosition: point, mouseButton: button) {
            down.flags = flags
            down.setIntegerValueField(.mouseEventClickState, value: Int64(click))
            down.post(tap: .cghidEventTap)
        }
        if let up = CGEvent(mouseEventSource: nil, mouseType: types.up, mouseCursorPosition: point, mouseButton: button) {
            up.flags = flags
            up.setIntegerValueField(.mouseEventClickState, value: Int64(click))
            up.post(tap: .cghidEventTap)
        }
    }
}

func postMouseButton(_ point: CGPoint, button: CGMouseButton, down: Bool, modifiers: [String] = []) {
    let types = mouseEventTypes(button)
    let type = down ? types.down : types.up
    let flags = (try? modifierFlags(modifiers)) ?? []
    if let event = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: button) {
        event.flags = flags
        event.setIntegerValueField(.mouseEventClickState, value: 1)
        event.post(tap: .cghidEventTap)
    }
}

func postDrag(from: CGPoint, to: CGPoint, button: CGMouseButton, durationMs: Int, modifiers: [String] = []) {
    let types = mouseEventTypes(button)
    let downType = types.down
    let dragType: CGEventType = button == .right ? .rightMouseDragged : .leftMouseDragged
    let upType = types.up
    let flags = (try? modifierFlags(modifiers)) ?? []
    if let down = CGEvent(mouseEventSource: nil, mouseType: downType, mouseCursorPosition: from, mouseButton: button) {
        down.setIntegerValueField(.mouseEventClickState, value: 1)
        down.post(tap: .cghidEventTap)
    }
    let steps = max(8, min(30, durationMs / 20))
    let delay = Double(max(1, durationMs)) / 1000.0 / Double(steps + 1)
    for index in 1...steps {
        let progress = CGFloat(index) / CGFloat(steps + 1)
        let point = CGPoint(
            x: from.x + (to.x - from.x) * progress,
            y: from.y + (to.y - from.y) * progress
        )
        if let drag = CGEvent(mouseEventSource: nil, mouseType: dragType, mouseCursorPosition: point, mouseButton: button) {
            drag.flags = flags
            drag.setIntegerValueField(.mouseEventClickState, value: 1)
            drag.post(tap: .cghidEventTap)
        }
        Thread.sleep(forTimeInterval: delay)
    }
    if let up = CGEvent(mouseEventSource: nil, mouseType: upType, mouseCursorPosition: to, mouseButton: button) {
        up.flags = flags
        up.setIntegerValueField(.mouseEventClickState, value: 1)
        up.post(tap: .cghidEventTap)
    }
}

func postUnicode(_ characters: [UniChar]) {
    guard !characters.isEmpty else { return }
    var buffer = characters
    if let down = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) {
        down.keyboardSetUnicodeString(stringLength: buffer.count, unicodeString: &buffer)
        down.post(tap: .cghidEventTap)
    }
    if let up = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false) {
        up.keyboardSetUnicodeString(stringLength: buffer.count, unicodeString: &buffer)
        up.post(tap: .cghidEventTap)
    }
}

let keyCodes: [String: CGKeyCode] = [
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29,
    "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
    "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "escape": 53,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "delete": 117,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111
]

func postKey(_ key: String, modifiers: [String], holdMs: Int = 0) throws {
    guard let code = keyCodes[key.lowercased()] else {
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "unsupported key: \(key)"])
    }
    let flags = try modifierFlags(modifiers)
    if let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true) {
        down.flags = flags
        down.post(tap: .cghidEventTap)
    }
    if holdMs > 0 {
        Thread.sleep(forTimeInterval: Double(holdMs) / 1000.0)
    }
    if let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false) {
        up.flags = flags
        up.post(tap: .cghidEventTap)
    }
}

func postText(_ text: String) {
    let units = Array(text.utf16)
    var index = 0
    while index < units.count {
        if units[index] == 10 {
            if let down = CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: true) { down.post(tap: .cghidEventTap) }
            if let up = CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: false) { up.post(tap: .cghidEventTap) }
            index += 1
            continue
        }
        var chunk: [UniChar] = []
        while index < units.count, units[index] != 10, chunk.count < 16 {
            chunk.append(units[index])
            index += 1
        }
        postUnicode(chunk)
    }
}

/// 键盘上敲得出来的字 → (键码, 要不要 Shift)。按美式布局:投屏(iPhone 镜像)这类界面只收真实按键,
/// 收不下 Unicode 字符串事件(ADR 0123 P3 的 `keys` 输入方式)。
let shiftedKeys: [Character: Character] = [
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\", ":": ";", "\"": "'", "<": ",", ">": ".", "?": "/", "~": "`",
]

func keyStroke(_ character: Character) -> (code: CGKeyCode, shift: Bool)? {
    switch character {
    case " ": return (keyCodes["space"]!, false)
    case "\n": return (keyCodes["enter"]!, false)
    case "\t": return (keyCodes["tab"]!, false)
    default: break
    }
    if let base = shiftedKeys[character], let code = keyCodes[String(base)] { return (code, true) }
    if character.isUppercase, let code = keyCodes[String(character).lowercased()] { return (code, true) }
    if let code = keyCodes[String(character)] { return (code, false) }
    return nil
}

func requireTypeable(_ text: String) throws {
    if let missing = text.first(where: { keyStroke($0) == nil }) {
        throw ToolError(code: "keys_untypeable", message: "\"\(missing)\" can't be typed as a key on this keyboard; use via \"paste\".")
    }
}

/// 一下里的几个键依次按下抬起(节奏由上层的 `typing` 管;键与键之间只留事件需要的一点间隔)。
func postTypedKeys(_ text: String) throws {
    try requireTypeable(text)
    for character in text {
        let stroke = keyStroke(character)!
        let flags: CGEventFlags = stroke.shift ? .maskShift : []
        for down in [true, false] {
            if let event = CGEvent(keyboardEventSource: nil, virtualKey: stroke.code, keyDown: down) {
                event.flags = flags
                event.post(tap: .cghidEventTap)
            }
        }
        Thread.sleep(forTimeInterval: 0.01)
    }
}

/// 经剪贴板粘贴:存下剪贴板里每一项的每一种类型、写入文字、⌘V、再原样还原 —— 用户刚复制的东西不丢。
func pasteText(_ text: String) {
    let board = NSPasteboard.general
    let saved: [[(NSPasteboard.PasteboardType, Data)]] = (board.pasteboardItems ?? []).map { item in
        item.types.compactMap { type in item.data(forType: type).map { (type, $0) } }
    }
    board.clearContents()
    board.setString(text, forType: .string)
    for down in [true, false] {
        if let event = CGEvent(keyboardEventSource: nil, virtualKey: keyCodes["v"]!, keyDown: down) {
            event.flags = .maskCommand
            event.post(tap: .cghidEventTap)
        }
    }
    // 目标应用处理 ⌘V 时才去读剪贴板;还原得太早它读到的就是旧内容。
    Thread.sleep(forTimeInterval: 0.4)
    board.clearContents()
    let restored: [NSPasteboardItem] = saved.map { entries in
        let item = NSPasteboardItem()
        for (type, data) in entries { item.setData(data, forType: type) }
        return item
    }
    if !restored.isEmpty { board.writeObjects(restored) }
}

/// 接管:激活目标。已经在前台就不再激活(一次 act 里接管过一次,后面的步骤不再抖一下)。
func activate(_ pid: Int32) throws {
    if NSWorkspace.shared.frontmostApplication?.processIdentifier == pid { return }
    guard NSRunningApplication(processIdentifier: pid) != nil else {
        throw NSError(domain: "MosaelWindowTools", code: 404, userInfo: [NSLocalizedDescriptionKey: "app not found: \(pid)"])
    }
    guard bringToFront(pid) else {
        throw NSError(domain: "MosaelWindowTools", code: 503, userInfo: [NSLocalizedDescriptionKey: "could not bring app \(pid) to the front"])
    }
    //: 目标窗口在另一个空间时，切空间有一段动画:等到它有窗口到了当前空间再动手(最多 2 秒)。
    for _ in 0..<40 {
        if hasOnscreenWindow(pid) { break }
        RunLoop.current.run(until: Date().addingTimeInterval(0.05))
    }
    Thread.sleep(forTimeInterval: 0.15)
}

func hasOnscreenWindow(_ pid: Int32) -> Bool {
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    guard let raw = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else { return false }
    return raw.contains { item in
        (item[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid && (item[kCGWindowLayer as String] as? NSNumber)?.intValue == 0
    }
}

/// 真输入前确认这个点所在的最上层窗口就是目标 App。菜单栏(y ≤ 40)单独放行。
func targetIsFrontmost(_ pid: Int32, _ point: CGPoint) -> Bool {
    if point.y <= 40 { return true }
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    guard let raw = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else { return false }
    for item in raw {
        guard let layer = (item[kCGWindowLayer as String] as? NSNumber)?.intValue, layer == 0,
              let bounds = item[kCGWindowBounds as String] as? [String: NSNumber] else { continue }
        let frame = CGRect(
            x: bounds["X"]?.doubleValue ?? 0,
            y: bounds["Y"]?.doubleValue ?? 0,
            width: bounds["Width"]?.doubleValue ?? 0,
            height: bounds["Height"]?.doubleValue ?? 0
        )
        if frame.contains(point) {
            return (item[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid
        }
    }
    return false
}

func performAction(_ request: [String: Any]) throws -> [String: Any] {
    guard let action = request["action"] as? String else {
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "action is required"])
    }
    guard let pidNumber = request["pid"] as? NSNumber else {
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "pid is required"])
    }
    let pid = pidNumber.int32Value
    guard let pointObject = request["point"] as? [String: Any],
          let x = (pointObject["x"] as? NSNumber)?.doubleValue,
          let y = (pointObject["y"] as? NSNumber)?.doubleValue else {
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "point is required"])
    }
    let point = CGPoint(x: x, y: y)
    let clickTarget = (request["clickTarget"] as? NSNumber)?.boolValue ?? true
    try activate(pid)
    guard targetIsFrontmost(pid, point) else {
        throw NSError(domain: "MosaelWindowTools", code: 409, userInfo: [NSLocalizedDescriptionKey: "the target window is not frontmost; nothing was sent"])
    }
    var dragEnd: CGPoint? = nil
    switch action {
    case "click":
        let buttonName = request["button"] as? String ?? "left"
        let modifiers = request["modifiers"] as? [String] ?? []
        let count = max(1, min(3, (request["clickCount"] as? NSNumber)?.intValue ?? 1))
        postClick(point, button: mouseButton(buttonName), count: count, modifiers: modifiers)
    case "hover":
        let modifiers = request["modifiers"] as? [String] ?? []
        if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left) {
            move.flags = (try? modifierFlags(modifiers)) ?? []
            move.post(tap: .cghidEventTap)
        }
    case "down", "up":
        let buttonName = request["button"] as? String ?? "left"
        let modifiers = request["modifiers"] as? [String] ?? []
        postMouseButton(point, button: mouseButton(buttonName), down: action == "down", modifiers: modifiers)
    case "type":
        let typed = try strokes(request)
        let mode = request["textMode"] as? String ?? "unicode"
        //: 敲不出来的字先整段查一遍 —— 别打到一半才发现。
        if mode == "keys" { try requireTypeable(typed.map(\.text).joined()) }
        if clickTarget {
            postClick(point, button: .left, count: 1)
            Thread.sleep(forTimeInterval: 0.08)
        }
        if mode == "paste" {
            pasteText(typed.map(\.text).joined())
        } else {
            for stroke in typed {
                if mode == "keys" { try postTypedKeys(stroke.text) } else { postText(stroke.text) }
                if stroke.delay > 0 { Thread.sleep(forTimeInterval: stroke.delay) }
            }
        }
    case "key":
        guard let key = request["key"] as? String, !key.isEmpty else {
            throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "key is required"])
        }
        let modifiers = request["modifiers"] as? [String] ?? []
        let hold = max(0, min(300000, (request["holdMs"] as? NSNumber)?.intValue ?? 0))
        if clickTarget {
            postClick(point, button: .left, count: 1)
            Thread.sleep(forTimeInterval: 0.08)
        }
        try postKey(key, modifiers: modifiers, holdMs: hold)
    case "drag":
        guard let toPointObject = request["toPoint"] as? [String: Any],
              let toX = (toPointObject["x"] as? NSNumber)?.doubleValue,
              let toY = (toPointObject["y"] as? NSNumber)?.doubleValue else {
            throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "toPoint is required"])
        }
        let toPoint = CGPoint(x: toX, y: toY)
        guard targetIsFrontmost(pid, toPoint) else {
            throw NSError(domain: "MosaelWindowTools", code: 409, userInfo: [NSLocalizedDescriptionKey: "the drag end is not over the target app; nothing was sent"])
        }
        let buttonName = request["button"] as? String ?? "left"
        let modifiers = request["modifiers"] as? [String] ?? []
        let duration = max(100, min(2000, (request["durationMs"] as? NSNumber)?.intValue ?? 300))
        postDrag(from: point, to: toPoint, button: mouseButton(buttonName), durationMs: duration, modifiers: modifiers)
        dragEnd = toPoint
    case "scroll":
        let dy = (request["dy"] as? NSNumber)?.int32Value ?? 0
        let dx = (request["dx"] as? NSNumber)?.int32Value ?? 0
        if dy == 0 && dx == 0 {
            throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "dx or dy is required"])
        }
        if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left) {
            move.post(tap: .cghidEventTap)
        }
        if let scroll = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: dy * 20, wheel2: dx * 20, wheel3: 0) {
            scroll.location = point
            scroll.post(tap: .cghidEventTap)
        }
    default:
        throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "unknown action: \(action)"])
    }
    if let dragEnd {
        return ["ok": true, "action": action, "point": ["x": x, "y": y], "toPoint": [
            "x": dragEnd.x,
            "y": dragEnd.y,
        ]]
    }
    return ["ok": true, "action": action, "point": ["x": x, "y": y]]
}

func performFromStdin() -> [String: Any] {
    do {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let object = try JSONSerialization.jsonObject(with: data)
        guard let request = object as? [String: Any] else {
            throw NSError(domain: "MosaelWindowTools", code: 400, userInfo: [NSLocalizedDescriptionKey: "perform needs a JSON object"])
        }
        return try performAction(request)
    } catch let error as ToolError {
        return ["error": ["code": error.code, "message": error.message]]
    } catch {
        return ["error": ["message": String(describing: error)]]
    }
}

func axActFromStdin() -> [String: Any] {
    do {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard let request = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw ToolError(code: "ax_bad_request", message: "ax-act needs a JSON object")
        }
        return try axAct(request)
    } catch let error as ToolError {
        return ["error": ["code": error.code, "message": error.message]]
    } catch {
        return ["error": ["message": String(describing: error)]]
    }
}

func readStdinObject() -> [String: Any] {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
}

let arguments = CommandLine.arguments
if arguments.count < 2 {
    FileHandle.standardError.write(Data("usage: macos-window-tools windows | permissions | request-permission <accessibility|screen> | ax <pid> | ocr | perform | ax-act | front | restore\n".utf8))
    exit(2)
}

switch arguments[1] {
case "windows":
    WindowJSON.write(listWindows())
case "permissions":
    WindowJSON.write(permissionStatus())
case "ocr":
    let data = FileHandle.standardInput.readDataToEndOfFile()
    if let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let image = object["image"] as? String {
        WindowJSON.write(ocrImage(image))
    } else {
        WindowJSON.write(["error": ["message": "ocr needs {image: base64}"]])
    }
case "request-permission":
    guard arguments.count >= 3 else {
        FileHandle.standardError.write(Data("request-permission needs accessibility or screen\n".utf8))
        exit(2)
    }
    WindowJSON.write(["granted": requestPermission(arguments[2])])
case "ax":
    guard arguments.count >= 3, let pid = Int32(arguments[2]) else {
        FileHandle.standardError.write(Data("ax needs a numeric pid\n".utf8))
        exit(2)
    }
    WindowJSON.write(accessibilityTree(pid))
case "perform":
    WindowJSON.write(performFromStdin())
case "ax-act":
    WindowJSON.write(axActFromStdin())
case "front":
    WindowJSON.write(frontState())
case "restore":
    WindowJSON.write(restoreState(readStdinObject()))
default:
    FileHandle.standardError.write(Data("unknown subcommand: \(arguments[1])\n".utf8))
    exit(2)
}
