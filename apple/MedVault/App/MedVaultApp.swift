import LocalAuthentication
import SwiftUI

@main
struct MedVaultApp: App {
    @State private var model = AppModel()
    @State private var lock = AppLock()

    init() {
        // Left over from a previous run: reports opened in Quick Look, upload bodies.
        SecureFiles.clearTemp()
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .environment(lock)
                .preferredColorScheme(model.theme.colorScheme)
                .tint(Color.accentColor)
        }
    }
}

/// Locks the app after it has been in the background for the chosen time, and unlocks with
/// Face ID, Touch ID or the device passcode.
@Observable
final class AppLock {
    var locked = false
    private var backgroundedAt: Date?

    func didEnterBackground() {
        backgroundedAt = Date()
    }

    func willEnterForeground(after seconds: Int, enabled: Bool) {
        defer { backgroundedAt = nil }
        guard enabled, let t = backgroundedAt else { return }
        if Date().timeIntervalSince(t) >= Double(seconds) { locked = true }
    }

    func lockNow() { locked = true }

    @MainActor
    func unlock() async {
        let ctx = LAContext()
        ctx.localizedFallbackTitle = "Use Passcode"
        var error: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            // No passcode on the device: nothing to unlock with.
            locked = false
            return
        }
        if (try? await ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "Unlock MedVault")) == true {
            locked = false
        }
    }
}

enum Cover: Equatable {
    case none, locked, privacy, recording
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(AppLock.self) private var lock
    @Environment(\.scenePhase) private var phase
    @State private var captured = UIScreen.main.isCaptured

    private var cover: Cover {
        if lock.locked { return .locked }
        if phase != .active { return .privacy }
        if captured { return .recording }
        return .none
    }

    var body: some View {
        @Bindable var model = model
        Group {
            if model.isSignedIn {
                MainView()
            } else {
                LoginView()
            }
        }
        .sheet(isPresented: $model.vaultLocked) {
            UnlockVaultView()
                .interactiveDismissDisabled()
        }
        .sheet(item: $model.certificatePrompt) { cert in
            CertificatePrompt(cert: cert)
        }
        // The lock screen and privacy cover sit in their own window above everything, sheets
        // and full-screen viewers included, so nothing of the vault shows while locked, in the
        // app switcher snapshot, or while the screen is recorded or mirrored.
        .onChange(of: cover, initial: true) { _, new in
            CoverWindow.shared.show(new, lock: lock)
        }
        .onChange(of: phase) { _, new in
            switch new {
            case .background:
                lock.didEnterBackground()
                if model.lockAfter == 0 && model.isSignedIn && model.deviceHasPasscode { lock.lockNow() }
            case .active:
                lock.willEnterForeground(after: model.lockAfter, enabled: model.isSignedIn && model.deviceHasPasscode)
                if model.isSignedIn {
                    let api = model.api
                    Task {
                        if await HealthSync.shared.syncIfDue(api: api) {
                            await MainActor.run { model.refreshTick += 1 }
                        }
                    }
                }
            default:
                break
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIScreen.capturedDidChangeNotification)) { _ in
            captured = UIScreen.main.isCaptured
        }
        .task {
            if model.isSignedIn && model.deviceHasPasscode { lock.lockNow() }
        }
    }
}

/// A window above the app's own, holding the lock screen or the privacy cover.
final class CoverWindow {
    static let shared = CoverWindow()
    private var window: UIWindow?

    func show(_ cover: Cover, lock: AppLock) {
        guard cover != .none else {
            window?.isHidden = true
            window = nil
            return
        }
        guard let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first else { return }
        let view: AnyView
        switch cover {
        case .locked: view = AnyView(LockScreen().environment(lock))
        case .recording: view = AnyView(PrivacyCover(message: "Hidden while the screen is being recorded or mirrored."))
        default: view = AnyView(PrivacyCover())
        }
        let w = window ?? UIWindow(windowScene: scene)
        w.windowLevel = .alert + 1
        let host = UIHostingController(rootView: view.tint(Color.accentColor))
        host.view.backgroundColor = .clear
        w.rootViewController = host
        w.overrideUserInterfaceStyle = scene.windows.first?.overrideUserInterfaceStyle ?? .unspecified
        w.isHidden = false
        window = w
    }
}

struct PrivacyCover: View {
    var message: String?

    var body: some View {
        ZStack {
            Color("LaunchBackground").ignoresSafeArea()
            VStack(spacing: 16) {
                Image(systemName: "lock.shield")
                    .font(.system(size: 56))
                    .foregroundStyle(.tint)
                Text("MedVault").font(.title2.bold())
                if let message {
                    Text(message).font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center).padding(.horizontal)
                }
            }
        }
    }
}

struct LockScreen: View {
    @Environment(AppLock.self) private var lock

    var body: some View {
        ZStack {
            Color("LaunchBackground").ignoresSafeArea()
            VStack(spacing: 20) {
                Image(systemName: "lock.shield")
                    .font(.system(size: 64))
                    .foregroundStyle(.tint)
                Text("MedVault is locked").font(.title2.bold())
                Button {
                    Task { await lock.unlock() }
                } label: {
                    Label("Unlock", systemImage: "faceid")
                        .frame(minWidth: 180)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
            }
        }
        .task { await lock.unlock() }
    }
}
