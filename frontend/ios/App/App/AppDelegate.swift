import UIKit
import WebKit
import Capacitor

@UIApplicationMain
class AppDelegate: UIResponder, UIApplicationDelegate {

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        // Override point for customization after application launch.
        return true
    }

    // The window, opened URLs and universal links belong to the scene
    // (SceneDelegate below): under the scene lifecycle iOS no longer calls the
    // application(_:open:options:) and application(_:continue:) of this class.
}

/// The app's one window. Here rather than in its own file so the Xcode project
/// needs no new entry; Info.plist names it in UIApplicationSceneManifest.
class SceneDelegate: UIResponder, UIWindowSceneDelegate {

    /// Set by UIKit from Main.storyboard (UISceneStoryboardFile).
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        // Launched by opening a book: the page isn't loaded yet; it scans the
        // folder when it starts.
        open(connectionOptions.urlContexts, notify: false)
        for userActivity in connectionOptions.userActivities {
            self.scene(scene, continue: userActivity)
        }
    }

    func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
        open(URLContexts, notify: true)
    }

    func scene(_ scene: UIScene, continue userActivity: NSUserActivity) {
        // Universal links, passed on to Capacitor as the app delegate used to.
        _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, continue: userActivity) { _ in }
    }

    private func open(_ contexts: Set<UIOpenURLContext>, notify: Bool) {
        var received = false
        for context in contexts {
            let url = context.url
            // A book handed over by Files / the share sheet / AirDrop.
            if url.isFileURL, OpenedBooks.receive(url) {
                received = true
                continue
            }
            var options: [UIApplication.OpenURLOptionsKey: Any] = [:]
            if let source = context.options.sourceApplication {
                options[.sourceApplication] = source
            }
            _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, open: url, options: options)
        }
        // App already running: tell the page.
        if received, notify, let bridge = (window?.rootViewController as? CAPBridgeViewController)?.bridge {
            bridge.triggerWindowJSEvent(eventName: "beepubFileOpened")
        }
    }
}

// MARK: - Books opened from other apps

enum OpenedBooks {
    /// What the server's upload accepts (see CFBundleDocumentTypes in Info.plist
    /// and UPLOAD_EXTENSIONS in src/lib/bookFormats.ts).
    private static let bookExtensions: Set<String> = ["epub", "pdf", "mobi", "azw3", "fb2", "fbz", "txt", "cbz", "cbr", "cb7"]
    /// Caches/opened-books, read by the web app through the Filesystem plugin
    /// (Directory.Cache). Must match INBOX in openedFiles.ts.
    private static let openedBooksFolder = "opened-books"

    /// Copy the file into the app's own sandbox, where the web app picks it up
    /// (when it starts, or at once through the window event). The web side
    /// decides where it goes: the device library or a server library.
    static func receive(_ url: URL) -> Bool {
        guard bookExtensions.contains(url.pathExtension.lowercased()) else { return false }
        let fm = FileManager.default
        guard let caches = fm.urls(for: .cachesDirectory, in: .userDomainMask).first else { return false }
        let folder = caches.appendingPathComponent(openedBooksFolder, isDirectory: true)

        // A file opened in place (iCloud Drive, another app's container) needs
        // security-scoped access; a copy iOS already put in Documents/Inbox does
        // not, and then this is a harmless false.
        let scoped = url.startAccessingSecurityScopedResource()
        defer {
            if scoped { url.stopAccessingSecurityScopedResource() }
        }

        // "<millis>-<short id>_<original name>": sorts by arrival, never collides,
        // and the web side recovers the name after the first "_".
        let stamp = Int(Date().timeIntervalSince1970 * 1000)
        let shortId = UUID().uuidString.prefix(8)
        let dest = folder.appendingPathComponent("\(stamp)-\(shortId)_\(url.lastPathComponent)")

        var copyError: Error?
        var coordinatorError: NSError?
        do {
            try fm.createDirectory(at: folder, withIntermediateDirectories: true)
            // A coordinated read makes iCloud download the file first.
            NSFileCoordinator().coordinate(readingItemAt: url, options: [.withoutChanges], error: &coordinatorError) { readURL in
                do {
                    try fm.copyItem(at: readURL, to: dest)
                } catch {
                    copyError = error
                }
            }
        } catch {
            copyError = error
        }
        if let error = copyError ?? coordinatorError {
            NSLog("BeePub: could not receive \(url.lastPathComponent): \(error)")
            return false
        }

        // A copy iOS made for us in Documents/Inbox is ours to clean up.
        if url.deletingLastPathComponent().lastPathComponent == "Inbox" {
            try? fm.removeItem(at: url)
        }
        return true
    }
}

// MARK: - The app's page and a book's

/// Main.storyboard's view controller: Capacitor's, with `FrameGuard` between
/// it and the web view.
class BridgeViewController: CAPBridgeViewController {
    private var frameGuard: FrameGuard?

    override func capacitorDidLoad() {
        super.capacitorDidLoad()
        // (Stops here if a new version of Capacitor is built another way:
        // look at what WebViewDelegationHandler does by then.)
        guard let webView, let handler = (bridge as? CapacitorBridge)?.webViewDelegationHandler,
              webView.navigationDelegate === handler, webView.uiDelegate === handler else {
            fatalError("Capacitor's web view is not set up as FrameGuard expects")
        }
        let frameGuard = FrameGuard(handler)
        let messages = webView.configuration.userContentController
        messages.removeScriptMessageHandler(forName: "bridge")
        messages.add(frameGuard, name: "bridge")
        webView.navigationDelegate = frameGuard
        webView.uiDelegate = frameGuard
        self.frameGuard = frameGuard
    }
}

/// Lets only the app's own page ask for what is native. Capacitor takes a
/// message from any frame, and the reader shows a book's page in one: whatever
/// ran there would have the plugins, and with them the login and the files.
/// Nor does a frame go anywhere but to the page of a book.
///
/// All else goes to Capacitor's own handler as before.
class FrameGuard: NSObject, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    private let handler: WebViewDelegationHandler

    init(_ handler: WebViewDelegationHandler) {
        self.handler = handler
    }

    override func responds(to selector: Selector!) -> Bool {
        super.responds(to: selector) || handler.responds(to: selector)
    }

    override func forwardingTarget(for selector: Selector!) -> Any? {
        handler.responds(to: selector) ? handler : super.forwardingTarget(for: selector)
    }

    private func isApp(_ frame: WKFrameInfo) -> Bool {
        guard frame.isMainFrame, let app = handler.bridge?.config.serverURL else { return false }
        let origin = frame.securityOrigin
        return origin.protocol == app.scheme && origin.host == app.host && origin.port == app.port ?? 0
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard isApp(message.frameInfo) else {
            NSLog("BeePub: a message from another frame was dropped")
            return
        }
        handler.userContentController(controller, didReceive: message)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let frame = action.targetFrame, !frame.isMainFrame,
           !["blob", "about"].contains(action.request.url?.scheme?.lowercased()) {
            decisionHandler(.cancel)
            return
        }
        handler.webView(webView, decidePolicyFor: action, decisionHandler: decisionHandler)
    }

    /// (Capacitor answers some prompts itself, with the app's cookies.)
    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        guard isApp(frame) else {
            completionHandler(nil)
            return
        }
        handler.webView(webView, runJavaScriptTextInputPanelWithPrompt: prompt, defaultText: defaultText,
                        initiatedByFrame: frame, completionHandler: completionHandler)
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(isApp(frame) ? .grant : .deny)
    }
}
