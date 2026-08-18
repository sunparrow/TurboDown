// TurboDown 原生 macOS 应用壳
// Swift + AppKit + WKWebView：无边框毛玻璃窗口、原生菜单、剪贴板监听、后端托管
import AppKit
import WebKit

// MARK: - 后端托管（内置 Python 服务）
final class Backend {
    static let serverURL = URL(string: "http://127.0.0.1:8866")!
    private var proc: Process?

    /// 探测并启动后端，最多等待 30 秒
    func ensureRunning() {
        if isUp(timeout: 2) { NSLog("[TurboDown] 复用已运行的后端服务"); return }
        startProcess()
        var waited = 0.0
        while waited < 30 {
            if isUp(timeout: 2) { NSLog("[TurboDown] 后端已就绪"); return }
            Thread.sleep(forTimeInterval: 0.4)
            waited += 0.4
        }
        NSLog("[TurboDown] 后端启动超时，请检查 %@", logPath().path)
    }

    private func isUp(timeout: TimeInterval) -> Bool {
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        var req = URLRequest(url: Backend.serverURL.appendingPathComponent("api/state"))
        req.timeoutInterval = timeout
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 { ok = true }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 1.0)
        return ok
    }

    private func logPath() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("turbodown-server.log")
    }

    private func startProcess() {
        guard let res = Bundle.main.resourceURL else { return }
        let serverDir = res.appendingPathComponent("server", isDirectory: true)
        let py = serverDir.appendingPathComponent(".venv/bin/python")
        let script = serverDir.appendingPathComponent("server.py")
        guard FileManager.default.fileExists(atPath: py.path),
              FileManager.default.fileExists(atPath: script.path) else {
            NSLog("[TurboDown] 未找到内置后端资源: %@", serverDir.path)
            return
        }
        FileManager.default.createFile(atPath: logPath().path, contents: nil)
        let fh = try? FileHandle(forWritingTo: logPath())
        let p = Process()
        p.executableURL = py
        p.arguments = [script.path]
        var env = ProcessInfo.processInfo.environment
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("TurboDown", isDirectory: true)
        try? FileManager.default.createDirectory(at: appSupport, withIntermediateDirectories: true)
        env["TURBODOWN_DATA_DIR"] = appSupport.path
        env["TURBODOWN_PORT"] = "8866"
        env["TURBODOWN_PARENT_PID"] = String(ProcessInfo.processInfo.processIdentifier)
        p.environment = env
        p.standardOutput = fh
        p.standardError = fh
        do {
            try p.run()
            proc = p
            NSLog("[TurboDown] 后端已启动 (pid=%d)", p.processIdentifier)
        } catch {
            NSLog("[TurboDown] 启动后端失败: %@", error.localizedDescription)
        }
    }

    func stop() {
        if let p = proc, p.isRunning {
            p.terminate()
            NSLog("[TurboDown] 后端已停止")
        }
    }
}

// MARK: - App 代理
final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    let backend = Backend()
    private var clipTimer: Timer?
    private var lastChangeCount = NSPasteboard.general.changeCount
    private var lastClipURL = ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        // 单实例保护：已有实例运行则激活它并退出
        let me = ProcessInfo.processInfo.processIdentifier
        for app in NSRunningApplication.runningApplications(withBundleIdentifier: "com.turbodown.app")
        where app.processIdentifier != me {
            app.activate(options: [.activateAllWindows])
            NSApp.terminate(nil)
            return
        }
        setupMenu()
        setupWindow()                          // 窗口立即显示，不等后端
        setupClipboardWatch()
        DispatchQueue.global().async { [weak self] in
            self?.backend.ensureRunning()      // 后端后台准备（页面会自动重试连接）
        }
        performUpdateCheck(showResult: false)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: 页面加载失败自动重试（后端未就绪时）
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        retryLoadIfNeeded(webView, error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        retryLoadIfNeeded(webView, error)
    }

    private func retryLoadIfNeeded(_ webView: WKWebView, _ error: Error) {
        let ns = error as NSError
        guard ns.domain == NSURLErrorDomain else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { [weak webView] in
            guard let wv = webView else { return }
            wv.load(URLRequest(url: Backend.serverURL))
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        backend.stop()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    // MARK: 原生菜单
    private func setupMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 TurboDown",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "新建下载…", action: #selector(newDownload), keyEquivalent: "n")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "检查更新…", action: #selector(checkForUpdates), keyEquivalent: "u")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏 TurboDown", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "退出 TurboDown", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        let winItem = NSMenuItem()
        mainMenu.addItem(winItem)
        let winMenu = NSMenu(title: "窗口")
        winMenu.addItem(withTitle: "刷新页面", action: #selector(reloadPage), keyEquivalent: "r")
        winMenu.addItem(.separator())
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        winItem.submenu = winMenu

        NSApp.mainMenu = mainMenu
    }

    @objc func newDownload() {
        webView.evaluateJavaScript("window.__tdNewDownload && window.__tdNewDownload()", completionHandler: nil)
    }

    @objc func reloadPage() {
        webView.reload()   // 更新前端代码后 ⌘R 即时生效
    }

    // MARK: 自动更新（GitHub Releases）
    @objc func checkForUpdates() {
        performUpdateCheck(showResult: true)
    }

    private func performUpdateCheck(showResult: Bool) {
        guard let repo = Bundle.main.object(forInfoDictionaryKey: "TDGitHubRepo") as? String,
              !repo.isEmpty else {
            if showResult { showPageToast("未配置更新源（Info.plist → TDGitHubRepo）", "err") }
            return
        }
        guard let url = URL(string: "https://api.github.com/repos/\(repo)/releases/latest") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 10
        req.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        req.setValue("TurboDown/1.0 (macOS)", forHTTPHeaderField: "User-Agent")
        URLSession.shared.dataTask(with: req) { [weak self] data, _, err in
            guard let self = self, let data = data, err == nil,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let tag = json["tag_name"] as? String,
                  let html = json["html_url"] as? String else {
                if showResult {
                    DispatchQueue.main.async { self?.showPageToast("检查更新失败：无法连接更新服务器", "err") }
                }
                return
            }
            let local = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "0"
            let remote = tag.trimmingCharacters(in: CharacterSet(charactersIn: "vV "))
            if Self.isNewer(remote, than: local) {
                let notes = (json["body"] as? String) ?? ""
                DispatchQueue.main.async { self.notifyPageUpdate(version: remote, url: html, notes: notes) }
            } else if showResult {
                DispatchQueue.main.async { self.showPageToast("已是最新版本（\(local)）") }
            }
        }.resume()
    }

    static func isNewer(_ a: String, than b: String) -> Bool {
        func comps(_ s: String) -> [Int] {
            s.split(separator: ".").map { Int($0) ?? 0 }
        }
        let ca = comps(a), cb = comps(b)
        let n = max(ca.count, cb.count)
        for i in 0..<n {
            let x = i < ca.count ? ca[i] : 0
            let y = i < cb.count ? cb[i] : 0
            if x != y { return x > y }
        }
        return false
    }

    private func notifyPageUpdate(version: String, url: String, notes: String) {
        let arr = [version, url, notes]
        guard let json = try? JSONSerialization.data(withJSONObject: arr) else { return }
        let js = "window.__tdUpdate && window.__tdUpdate(" + String(data: json, encoding: .utf8)! + ")"
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    private func showPageToast(_ msg: String, _ type: String = "ok") {
        let json = (try? JSONSerialization.data(withJSONObject: [msg, type])) ?? Data("[]".utf8)
        let js = "window.__tdToast && window.__tdToast(" + String(data: json, encoding: .utf8)! + ")"
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    // MARK: 窗口
    private func setupWindow() {
        let rect = NSRect(x: 0, y: 0, width: 1200, height: 780)
        window = NSWindow(contentRect: rect,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "TurboDown · 极速下载器"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.backgroundColor = NSColor(calibratedRed: 0.027, green: 0.043, blue: 0.086, alpha: 1)
        window.minSize = NSSize(width: 940, height: 600)
        window.center()
        window.setFrameAutosaveName("TurboDownMainWindow")

        // 毛玻璃背景层
        let vibrancy = NSVisualEffectView()
        vibrancy.material = .underWindowBackground
        vibrancy.blendingMode = .behindWindow
        vibrancy.state = .active
        vibrancy.frame = window.contentView!.bounds
        vibrancy.autoresizingMask = [.width, .height]
        window.contentView?.addSubview(vibrancy)

        // WebView
        let config = WKWebViewConfiguration()
        let uc = WKUserContentController()
        uc.addUserScript(WKUserScript(source: "window.__tdNative = true;",
                                      injectionTime: .atDocumentStart, forMainFrameOnly: true))
        uc.addUserScript(WKUserScript(source: """
        (function(){
          var o = console.log; console.log = function(){ try { window.webkit.messageHandlers.tdlog.postMessage(Array.prototype.slice.call(arguments).join(' ')); } catch(e){} o.apply(console, arguments); };
          var oe = console.error; console.error = function(){ try { window.webkit.messageHandlers.tdlog.postMessage('[err] ' + Array.prototype.slice.call(arguments).join(' ')); } catch(e){} oe.apply(console, arguments); };
          window.addEventListener('error', function(e){ try { window.webkit.messageHandlers.tdlog.postMessage('[js-error] ' + (e && (e.message || e.error) || 'unknown')); } catch(_){} });
        })();
        """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        uc.add(self, name: "tdlog")
        uc.add(self, name: "tdopenurl")
        uc.add(self, name: "tdwindow")
        config.userContentController = uc
        // 非持久化存储：每次启动全新加载，避免旧资源缓存
        config.websiteDataStore = WKWebsiteDataStore.nonPersistent()

        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.load(URLRequest(url: Backend.serverURL))
        window.contentView?.addSubview(webView, positioned: .above, relativeTo: vibrancy)
        window.makeKeyAndOrderFront(nil)
    }

    // MARK: 剪贴板监听（复制链接 → 弹下载气泡）
    private func setupClipboardWatch() {
        clipTimer = Timer.scheduledTimer(withTimeInterval: 0.8, repeats: true) { [weak self] _ in
            self?.checkClipboard()
        }
    }

    private func checkClipboard() {
        let pb = NSPasteboard.general
        guard pb.changeCount != lastChangeCount else { return }
        lastChangeCount = pb.changeCount
        guard let text = pb.string(forType: .string) else { return }
        guard let url = Self.extractURL(from: text), url != lastClipURL else { return }
        lastClipURL = url
        let json = (try? JSONSerialization.data(withJSONObject: [url])) ?? Data("[]".utf8)
        let js = "window.__tdClipboard && window.__tdClipboard(" + String(data: json, encoding: .utf8)! + ")"
        DispatchQueue.main.async { [weak self] in
            self?.webView.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    static func extractURL(from text: String) -> String? {
        guard let range = text.range(of: #"https?://[^\s"<>'）)】]+"#, options: .regularExpression) else { return nil }
        return String(text[range])
    }

    // MARK: 页面消息
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "tdlog", let s = message.body as? String {
            NSLog("[page] %@", s)
        } else if message.name == "tdopenurl", let s = message.body as? String, let u = URL(string: s) {
            NSWorkspace.shared.open(u)   // 用系统默认浏览器打开（下载更新页等）
        } else if message.name == "tdwindow", let d = message.body as? [String: Any] {
            // 顶栏拖拽移动窗口 / 双击缩放（macOS 窗口惯例）
            if let dx = (d["dx"] as? NSNumber)?.doubleValue,
               let dy = (d["dy"] as? NSNumber)?.doubleValue {
                let f = window.frame
                window.setFrameOrigin(NSPoint(x: f.origin.x + dx, y: f.origin.y - dy))
            } else if (d["t"] as? String) == "zoom" {
                window.zoom(nil)
            }
        }
    }
}

// MARK: - 入口
import Darwin

// 优雅处理 SIGTERM/SIGINT（强制 kill 时也能走 applicationWillTerminate 清理后端）
signal(SIGTERM) { _ in
    DispatchQueue.main.async { NSApp.terminate(nil) }
}
signal(SIGINT) { _ in
    DispatchQueue.main.async { NSApp.terminate(nil) }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
