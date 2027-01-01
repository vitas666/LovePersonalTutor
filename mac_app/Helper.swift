// 戀愛家教小幫手：在背景執行本機網頁，並讓公開網站用 lovetutor:// 喚起。
//
// 安全原則：任何網站都能打開 lovetutor:// 網址，所以它只能開啟本機頁面並預填名稱，
// 不會自動開始。使用者必須在本機頁面勾選同意，才會操作 LINE 或送出對話。

import AppKit
import ApplicationServices

let port = 8765

/// lovetutor://start?name=小晴 → http://127.0.0.1:8765/#/start/%E5%B0%8F%E6%99%B4
func page(for link: URL?) -> URL {
    let home = "http://127.0.0.1:\(port)/"
    guard let link, link.scheme == "lovetutor", link.host == "start" else { return URL(string: home)! }
    let items = URLComponents(url: link, resolvingAgainstBaseURL: false)?.queryItems
    let name = String((items?.first { $0.name == "name" }?.value ?? "").prefix(80))
    let safe = name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
    return URL(string: home + "#/start" + (safe.isEmpty ? "" : "/" + safe)) ?? URL(string: home)!
}

final class Helper: NSObject, NSApplicationDelegate {
    private var server: Process?
    private var opened = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        // 由網址喚起時，application(_:open:) 會負責打開頁面
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            if !self.opened { self.show(nil) }
        }
    }

    func application(_ application: NSApplication, open urls: [URL]) { show(urls.first) }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        show(nil)
        return false
    }

    func applicationWillTerminate(_ notification: Notification) { server?.terminate() }

    private func buildMenu() {
        let bar = NSMenu(), item = NSMenuItem(), menu = NSMenu()
        menu.addItem(withTitle: "打開戀愛家教", action: #selector(openHome), keyEquivalent: "o").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "結束", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.submenu = menu
        bar.addItem(item)
        NSApp.mainMenu = bar
    }

    @objc private func openHome() { show(nil) }

    private func show(_ link: URL?) {
        opened = true
        let target = page(for: link)
        if link?.host == "start" { askPermission() }
        startServer()
        waitUntilReady(tries: 60) { ready in
            if ready { NSWorkspace.shared.open(target) } else { self.explainFailure() }
        }
    }

    /// 第一次要操作 LINE 時，讓 macOS 跳出「輔助使用」的授權提示。已授權就不會出現。
    private func askPermission() {
        let prompt = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
        _ = AXIsProcessTrustedWithOptions(prompt as CFDictionary)
    }

    private func startServer() {
        guard server?.isRunning != true else { return }
        let info = Bundle.main.infoDictionary ?? [:]
        guard let python = info["HelperPython"] as? String, let script = info["HelperScript"] as? String else { return }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-B", script, "--no-open"]
        try? process.run()
        server = process
    }

    /// 確認回應的是戀愛家教，而不是剛好佔用同一個連接埠的其他程式。
    private func waitUntilReady(tries: Int, then done: @escaping (Bool) -> Void) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/status")!)
        request.timeoutInterval = 2
        URLSession.shared.dataTask(with: request) { data, _, _ in
            let json = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            DispatchQueue.main.async {
                if json?["ai_ready"] != nil { done(true); return }
                guard tries > 1 else { done(false); return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                    self.waitUntilReady(tries: tries - 1, then: done)
                }
            }
        }.resume()
    }

    private func explainFailure() {
        let alert = NSAlert()
        alert.messageText = "戀愛家教沒有成功啟動"
        alert.informativeText = "如果 macOS 詢問能否讀取「桌面」檔案夾，請按允許，再重新打開一次。也可能是其他程式佔用了連接埠 \(port)。"
        NSApp.activate()
        alert.runModal()
    }
}

// 只印出網址轉換結果，供測試使用
if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--page" {
    print(page(for: URL(string: CommandLine.arguments[2])).absoluteString)
    exit(0)
}

let app = NSApplication.shared
let helper = Helper()
app.delegate = helper
app.setActivationPolicy(.regular)
app.run()
