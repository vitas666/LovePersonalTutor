// 透過 macOS「輔助使用」操作官方 LINE 電腦版，按下「儲存聊天」。
// 只會按下列固定名稱的按鈕和搜尋到的聊天室，並用 Esc 關閉自己打開的選單；不輸入訊息、不傳送任何內容。
//
//   LineSaver status                    印出權限與 LINE 狀態（不跳提示、不操作 LINE）
//   LineSaver check                     檢查權限與 LINE 是否開啟（會跳出系統授權提示）
//   LineSaver save <聊天室> <存檔名稱>   儲存指定聊天室。名稱不完全相同時不儲存，改為印出相近的名稱

import AppKit
import ApplicationServices

enum UI {
    static let viewMenu = "顯示", chatsItem = "聊天"
    static let searchField = "搜尋聊天和訊息", clearSearch = "關閉搜尋欄位"
    static let allTab = "全部", chatSection = "聊天"
    static let more = "其他功能", saveChat = "儲存聊天"
    static let save = "儲存", cancel = "取消"
    static let filePrefix = "[LINE]"
}

struct Failure: Error { let message: String }

// MARK: - 輔助使用 API

func attribute(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(e, name as CFString, &value) == .success ? value : nil
}
func text(_ e: AXUIElement, _ name: String) -> String { attribute(e, name) as? String ?? "" }
func children(_ e: AXUIElement) -> [AXUIElement] {
    attribute(e, kAXChildrenAttribute) as? [AXUIElement] ?? []
}
func role(_ e: AXUIElement) -> String { text(e, kAXRoleAttribute) }
func labels(_ e: AXUIElement) -> [String] {
    [kAXTitleAttribute, kAXDescriptionAttribute].map { text(e, $0) }.filter { !$0.isEmpty }
}
func origin(_ e: AXUIElement) -> CGPoint? {
    guard let v = attribute(e, kAXPositionAttribute), CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
    var p = CGPoint.zero
    return AXValueGetValue(v as! AXValue, .cgPoint, &p) ? p : nil
}

func frame(_ e: AXUIElement) -> CGRect? {
    guard let p = origin(e), let v = attribute(e, kAXSizeAttribute), CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
    var s = CGSize.zero
    return AXValueGetValue(v as! AXValue, .cgSize, &s) ? CGRect(origin: p, size: s) : nil
}
func canPress(_ e: AXUIElement) -> Bool {
    var names: CFArray?
    guard AXUIElementCopyActionNames(e, &names) == .success else { return false }
    return (names as? [String] ?? []).contains(kAXPressAction)
}

/// 依序走訪；`into` 回傳 false 時不進入該元素的子層。
func find(_ root: AXUIElement, depth: Int = 14,
          into: (AXUIElement) -> Bool = { _ in true },
          where match: (AXUIElement) -> Bool) -> [AXUIElement] {
    var found: [AXUIElement] = []
    func walk(_ e: AXUIElement, _ left: Int) {
        if match(e) { found.append(e) }
        guard left > 0, into(e) else { return }
        for c in children(e) { walk(c, left - 1) }
    }
    walk(root, depth)
    return found
}
/// 找按鈕和欄位時不可以展開列表：LINE 會記住當時的列，之後換成搜尋結果時只給失效的元素。
/// 列表的內容一律依位置讀取。
func outsideLists(_ e: AXUIElement) -> Bool { ![kAXListRole, kAXRowRole].contains(role(e)) }
func button(_ title: String) -> (AXUIElement) -> Bool {
    { role($0) == kAXButtonRole && labels($0).contains(title) }
}

func press(_ e: AXUIElement, _ what: String) throws {
    let r = AXUIElementPerformAction(e, kAXPressAction as CFString)
    // 開啟選單或視窗時 LINE 可能來不及回應，所以逾時不算失敗，由下一步確認結果
    guard r == .success || r == .cannotComplete else {
        throw Failure(message: "無法按下「\(what)」（錯誤碼 \(r.rawValue)）")
    }
}
func wait<T>(_ seconds: Double, _ error: String, _ probe: () -> T?) throws -> T {
    let end = Date().addingTimeInterval(seconds)
    repeat {
        if let v = probe() { return v }
        usleep(200_000)
    } while Date() < end
    throw Failure(message: error)
}

// MARK: - LINE

/// LINE 的聊天室標題是「名稱, 其他資訊」，沒有其他資訊時只有名稱。
func isChat(_ e: AXUIElement, _ name: String) -> Bool {
    labels(e).contains { $0 == name || $0.hasPrefix(name + ", ") }
}
func rowLabel(_ row: AXUIElement) -> String {
    find(row, depth: 3) { !labels($0).isEmpty }.first.flatMap { labels($0).first } ?? ""
}

final class Line {
    let app: AXUIElement
    let pid: pid_t

    init() throws {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        guard session?["CGSSessionScreenIsLocked"] as? Bool != true else {
            throw Failure(message: "螢幕已鎖定，無法操作 LINE。請解鎖後再試一次，過程中不要讓螢幕關閉。")
        }
        guard let running = NSRunningApplication
            .runningApplications(withBundleIdentifier: "jp.naver.line.mac").first
        else { throw Failure(message: "LINE 沒有開啟。請先打開 LINE 並登入。") }
        pid = running.processIdentifier
        app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, 5)
    }

    var windows: [AXUIElement] { attribute(app, kAXWindowsAttribute) as? [AXUIElement] ?? [] }

    func showChatList() throws {
        guard let bar = attribute(app, kAXMenuBarAttribute) else {
            throw Failure(message: "讀不到 LINE 的選單列")
        }
        let menu = children(bar as! AXUIElement).first { text($0, kAXTitleAttribute) == UI.viewMenu }
        let item = menu.flatMap { m in
            find(m, depth: 3) { role($0) == kAXMenuItemRole && text($0, kAXTitleAttribute) == UI.chatsItem }.first
        }
        guard let item else {
            throw Failure(message: "找不到選單「顯示 > 聊天」。目前只支援繁體中文介面的 LINE。")
        }
        try press(item, UI.chatsItem)
    }

    /// 目前開啟的聊天室標題，位置和「其他功能」按鈕同一列。
    func moreButton(ifOpen name: String) -> AXUIElement? {
        for w in windows {
            let outside = find(w, into: outsideLists) { role($0) == kAXButtonRole }
            for more in outside where labels(more).contains(UI.more) {
                guard let m = origin(more) else { continue }
                if outside.contains(where: { b in
                    guard isChat(b, name), !labels(b).contains(UI.more), let o = origin(b) else { return false }
                    return abs(o.y - m.y) < 30 && o.x < m.x
                }) { return more }
            }
        }
        return nil
    }

    func isSearchField(_ e: AXUIElement) -> Bool {
        role(e) == kAXTextFieldRole && (labels(e) + [text(e, kAXPlaceholderValueAttribute)]).contains(UI.searchField)
    }

    var searchField: AXUIElement? {
        windows.lazy.flatMap { find($0, into: outsideLists, where: self.isSearchField) }.first
    }

    func setSearch(_ query: String) throws {
        guard let field = searchField else { throw Failure(message: "找不到 LINE 的搜尋欄。") }
        let r = AXUIElementSetAttributeValue(field, kAXValueAttribute as CFString, query as CFString)
        guard r == .success else { throw Failure(message: "無法在 LINE 的搜尋欄輸入文字。") }
    }

    func clearSearch() {
        for w in windows {
            if let b = find(w, into: outsideLists, where: button(UI.clearSearch)).first {
                AXUIElementPerformAction(b, kAXPressAction as CFString)
                return
            }
        }
    }

    /// 左側列表的範圍。
    var listFrame: CGRect? {
        windows.flatMap { find($0, into: outsideLists) { role($0) == kAXListRole } }
            .compactMap(frame).filter { $0.width > 100 && $0.height > 100 }.min { $0.minX < $1.minX }
    }

    /// 由上往下讀出搜尋結果的「聊天」區。區塊標題比聊天室矮，寫法是「聊天, 數量, 關閉清單」。
    /// 不含「訊息」區，以免選到只是提到這個名字的聊天室。LINE 有時不提供某些列的內容，這時回傳 nil。
    func chatResults() -> [AXUIElement]? {
        guard let box = listFrame else { return nil }
        var chats: [AXUIElement] = [], section = "", y = box.minY + 12
        while y < box.maxY {
            var hit: AXUIElement?
            AXUIElementCopyElementAtPosition(app, Float(box.midX), Float(y), &hit)
            guard let hit, !role(hit).isEmpty else { return nil }
            if role(hit) == kAXListRole { break } // 結果到此為止
            guard let f = frame(hit), f.width > box.width * 0.8, f.width <= box.width else { y += 10; continue }
            if f.height < 50 {
                section = rowLabel(hit).components(separatedBy: ", ")[0]
            } else if section.isEmpty {
                return nil // 還沒換成搜尋結果
            } else if section == UI.chatSection {
                chats.append(hit)
            }
            y = f.maxY + 10
        }
        return chats
    }

    /// 讀不到內容時，直接用滑鼠點第一筆搜尋結果，再把滑鼠移回原位。
    func clickFirstResult() {
        guard let box = listFrame else { return }
        AXUIElementSetAttributeValue(app, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
        usleep(400_000)
        let back = CGEvent(source: nil)?.location, point = CGPoint(x: box.minX + 120, y: box.minY + 70)
        var top: AXUIElement?, owner: pid_t = 0 // 確認最上面是 LINE，不會點到別的程式
        AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(point.x), Float(point.y), &top)
        guard let top, AXUIElementGetPid(top, &owner) == .success, owner == pid else { return }
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(60_000)
        }
        if let back { CGWarpMouseCursorPosition(back) }
    }

    enum Opened { case chat(AXUIElement), similar([String]) }

    /// 在「全部」搜尋名稱、點進去，再核對聊天室標題。標題不符就停止，不會存錯人。
    /// 沒有完全相同的名稱時，回傳相近的聊天室，不會點任何東西。
    func open(_ name: String) throws -> Opened {
        if let more = moreButton(ifOpen: name) { return .chat(more) }
        try showChatList()
        _ = try wait(8, "LINE 的聊天列表沒有出現。請確認已登入。") { searchField }
        if let all = windows.lazy.flatMap({ find($0, into: outsideLists) { role($0) == kAXRadioButtonRole && labels($0).contains(UI.allTab) } }).first {
            try press(all, UI.allTab)
        }
        defer { clearSearch() }
        for lastTry in [false, false, true] {
            clearSearch()
            usleep(700_000)
            try setSearch(name)
            usleep(1_000_000)
            if let chats = chatResults() {
                let same = chats.filter { isChat($0, name) }
                guard same.count < 2 else { throw Failure(message: "有 \(same.count) 個聊天室都叫「\(name)」，為避免選錯已停止。") }
                guard !chats.isEmpty else { throw Failure(message: "LINE 裡找不到「\(name)」，請確認名稱。") }
                guard let chat = same.first else { return .similar(chatNames(chats)) }
                try press(chat, name)
            } else if lastTry {
                clickFirstResult()
            } else { continue }
            if let more = try? wait(4, "", { () -> AXUIElement? in moreButton(ifOpen: name) }) { return .chat(more) }
        }
        throw Failure(message: "LINE 沒有打開「\(name)」的聊天室。請確認名稱和 LINE 顯示的完全相同，再試一次。")
    }

    /// 聊天室的選單是另一個小視窗，裡面沒有搜尋欄。
    var menuWindow: AXUIElement? {
        windows.first {
            (50..<400).contains(frame($0)?.width ?? 0) && find($0, into: outsideLists, where: isSearchField).isEmpty
        }
    }

    /// LINE 的選單只能用 Esc 關閉，而且聊天室有時會跟著關閉。只在選單開著時送給 LINE。
    func closeMenu() {
        guard menuWindow != nil else { return }
        for down in [true, false] {
            CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: down)?.postToPid(pid)
        }
        usleep(700_000)
    }

    /// 打開聊天室的選單，找出「儲存聊天」。等選單完全出現再讀；讀不到就關閉，從打開聊天室重來。
    func saveItem(in name: String) throws -> AXUIElement {
        for _ in 1...4 {
            closeMenu()
            guard case .chat(let more) = try open(name) else { break }
            try press(more, UI.more)
            usleep(1_200_000)
            if let item = menuWindow.flatMap({ find($0, where: button(UI.saveChat)).first }) { return item }
        }
        closeMenu()
        throw Failure(message: "聊天室的選單裡讀不到「儲存聊天」。請再試一次。")
    }

    struct Sheet { let field, save, cancel: AXUIElement; let name: String }

    func saveSheet() -> Sheet? {
        for w in windows {
            // 聊天內容很多，略過不看
            let all = find(w, into: outsideLists) {
                [kAXButtonRole, kAXTextFieldRole].contains(role($0))
            }
            guard let save = all.first(where: button(UI.save)),
                  let cancel = all.first(where: button(UI.cancel)),
                  let field = all.first(where: {
                      role($0) == kAXTextFieldRole && text($0, kAXValueAttribute).hasPrefix(UI.filePrefix)
                  }) else { continue }
            return Sheet(field: field, save: save, cancel: cancel, name: text(field, kAXValueAttribute))
        }
        return nil
    }

    /// 成功時回傳空陣列；沒有名稱完全相同的聊天室時，回傳相近的名稱。
    func save(_ name: String, as fileName: String) throws -> [String] {
        guard saveSheet() == nil else {
            throw Failure(message: "LINE 已經有一個存檔視窗開著，請先關閉它。")
        }
        try showChatList()
        _ = try wait(8, "LINE 的聊天列表沒有出現。請確認已登入。") { searchField }

        if case .similar(let names) = try open(name) { return names }
        try press(try saveItem(in: name), UI.saveChat)
        let sheet = try wait(10, "存檔視窗沒有出現。") { saveSheet() }

        do {
            // 第二次核對：LINE 的預設檔名就是聊天室名稱
            let expected = UI.filePrefix + name
            guard sheet.name == expected || sheet.name == expected + ".txt" else {
                throw Failure(message: "存檔視窗顯示的不是「\(name)」，為避免存錯聊天已取消。")
            }
            let r = AXUIElementSetAttributeValue(sheet.field, kAXValueAttribute as CFString, fileName as CFString)
            guard r == .success, text(sheet.field, kAXValueAttribute) == fileName else {
                throw Failure(message: "無法設定存檔名稱，已取消。")
            }
            try press(sheet.save, UI.save)
            return []
        } catch {
            AXUIElementPerformAction(sheet.cancel, kAXPressAction as CFString)
            throw error
        }
    }
}

// MARK: - 入口

func chatNames(_ rows: [AXUIElement]) -> [String] {
    rows.compactMap { rowLabel($0).components(separatedBy: ", ").first }.filter { !$0.isEmpty }
}

func run(_ args: [String]) throws {
    if args == ["status"] {
        let running = !NSRunningApplication.runningApplications(withBundleIdentifier: "jp.naver.line.mac").isEmpty
        print("{\"trusted\": \(AXIsProcessTrusted()), \"running\": \(running)}")
        return
    }
    let prompt = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: args.first == "check"]
    guard AXIsProcessTrustedWithOptions(prompt as CFDictionary) else {
        throw Failure(message: """
        還沒有「輔助使用」權限。
        請到「系統設定 > 隱私權與安全性 > 輔助使用」，開啟你用來執行程式的 App（「戀愛家教」或「終端機」），再試一次。
        """)
    }
    switch (args.first, args.count) {
    case ("check", 1):
        let line = try Line()
        try line.showChatList()
        _ = try wait(8, "LINE 的聊天列表沒有出現。請確認已登入。") { line.searchField }
        print("權限正常，LINE 已登入。")
    case ("save", 3):
        try Line().save(args[1], as: args[2]).forEach { print($0) }
    default:
        throw Failure(message: "用法：LineSaver status | check | save <聊天室> <存檔名稱>")
    }
}

do {
    try run(Array(CommandLine.arguments.dropFirst()))
} catch {
    let message = (error as? Failure)?.message ?? "\(error)"
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}
