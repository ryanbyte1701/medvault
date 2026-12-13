import Foundation
import LocalAuthentication
import Observation
import SwiftUI

enum ThemeChoice: String, CaseIterable, Identifiable {
    case system, light, dark
    var id: String { rawValue }
    var label: String { rawValue.capitalized }
    var colorScheme: ColorScheme? {
        switch self {
        case .system: return nil
        case .light: return .light
        case .dark: return .dark
        }
    }
}

/// App-wide state: where the server is, who is signed in, and the device-side privacy settings.
/// Secrets (session token, device token, approved certificates, allowed http hosts) live in the
/// Keychain; only non-sensitive preferences go to UserDefaults.
@Observable
final class AppModel {
    private enum K {
        static let server = "server"
        static let username = "username"
        static let token = "token"
        static let pins = "cert-pins"
        static let httpHosts = "http-hosts"
        static func device(_ server: String, _ user: String) -> String { "device:\(server)|\(user.lowercased())" }
    }

    private(set) var server: URL?
    private(set) var username: String?
    private(set) var token: String?
    private(set) var pins: Set<String>
    private(set) var httpHosts: Set<String>

    /// The server answered 423: the vault must be unlocked with its passphrase or recovery key.
    var vaultLocked = false
    /// A certificate the user may approve (trust on first use).
    var certificatePrompt: UntrustedCertificateError?
    /// Shown on the sign-in screen after the session ended.
    var signInMessage: String?
    /// Bumped to make screens reload (after unlocking, approving a certificate...).
    var refreshTick = 0

    var theme: ThemeChoice {
        didSet { UserDefaults.standard.set(theme.rawValue, forKey: "theme") }
    }

    /// Seconds in the background before the app locks itself; 0 locks right away.
    var lockAfter: Int {
        didSet { UserDefaults.standard.set(lockAfter, forKey: "lockAfter") }
    }

    init() {
        Keychain.migrateIfFreshInstall()
        server = Keychain.string(K.server).flatMap(URL.init(string:))
        username = Keychain.string(K.username)
        token = Keychain.string(K.token)
        pins = Self.loadSet(K.pins)
        httpHosts = Self.loadSet(K.httpHosts)
        theme = ThemeChoice(rawValue: UserDefaults.standard.string(forKey: "theme") ?? "") ?? .system
        lockAfter = UserDefaults.standard.object(forKey: "lockAfter") as? Int ?? 60
        Transport.shared.pins = { [weak self] in self?.pins ?? [] }
    }

    var isSignedIn: Bool { server != nil && token != nil }

    /// A client for the signed-in server. Views only exist while signed in, so this is set.
    var api: APIClient {
        client(for: server ?? URL(string: "https://invalid.invalid")!)
    }

    func client(for url: URL) -> APIClient {
        APIClient(baseURL: url, token: { [weak self] in self?.token }, allowHttp: { [weak self] host in
            self?.httpHosts.contains(host.lowercased()) ?? false
        })
    }

    // MARK: Sign-in

    func deviceToken(server: URL, username: String) -> String? {
        Keychain.string(K.device(server.absoluteString, username))
    }

    func signedIn(server: URL, username: String?, response: LoginResponse) {
        Keychain.set(server.absoluteString, for: K.server)
        Keychain.set(username, for: K.username)
        Keychain.set(response.token, for: K.token)
        if let device = response.device, let username {
            Keychain.set(device, for: K.device(server.absoluteString, username))
        }
        self.server = server
        self.username = username
        self.token = response.token
        signInMessage = nil
        vaultLocked = response.unlocked == false
    }

    func setUsername(_ name: String) {
        Keychain.set(name, for: K.username)
        username = name
    }

    func signOut(message: String? = nil, revoke: Bool = true) {
        if revoke, isSignedIn {
            let api = self.api
            Task { try? await api.logout() }
        }
        Keychain.set(nil as String?, for: K.token)
        token = nil
        vaultLocked = false
        signInMessage = message
        SecureFiles.clearTemp()
        SecureFiles.clearPending()
        // The next account may be someone else's vault.
        HealthSync.shared.unlink()
        ImageCache.shared.removeAll()
    }

    func allowHttp(_ host: String, _ allow: Bool) {
        if allow { httpHosts.insert(host.lowercased()) } else { httpHosts.remove(host.lowercased()) }
        Self.saveSet(httpHosts, K.httpHosts)
    }

    func approve(_ cert: UntrustedCertificateError) {
        pins.insert(cert.pinKey)
        Self.saveSet(pins, K.pins)
        certificatePrompt = nil
        refreshTick += 1
    }

    func forgetCertificates() {
        pins = []
        Self.saveSet(pins, K.pins)
    }

    // MARK: Errors

    /// Routes the errors every screen can hit. Returns the message to show inline, or nil when
    /// the error was handled here (vault locked, signed out, certificate prompt, cancelled).
    @discardableResult
    func handle(_ error: Error) -> String? {
        if error is CancellationError { return nil }
        if let e = error as? URLError, e.code == .cancelled { return nil }
        if let cert = error as? UntrustedCertificateError {
            certificatePrompt = cert
            return nil
        }
        if let api = error as? APIError {
            if api.isLocked { vaultLocked = true; return nil }
            if api.isUnauthorized && isSignedIn {
                signOut(message: "Your session ended. Please sign in again.", revoke: false)
                return nil
            }
            return api.message
        }
        if let e = error as? URLError {
            switch e.code {
            case .notConnectedToInternet: return "No internet connection."
            case .timedOut: return "The server didn't answer in time."
            case .cannotFindHost, .cannotConnectToHost: return "Couldn't reach the server. Check the address and your network."
            case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate:
                return "Couldn't make a secure connection to the server."
            default: return e.localizedDescription
            }
        }
        if error is DecodingError { return "The server sent a reply this app doesn't understand. Is it a MedVault server?" }
        return error.localizedDescription
    }

    // MARK: Device lock

    /// Whether the device has a passcode, without which the app can't lock itself.
    var deviceHasPasscode: Bool {
        LAContext().canEvaluatePolicy(.deviceOwnerAuthentication, error: nil)
    }

    private static func loadSet(_ key: String) -> Set<String> {
        guard let data = Keychain.data(key), let list = try? JSONDecoder().decode([String].self, from: data) else { return [] }
        return Set(list)
    }

    private static func saveSet(_ set: Set<String>, _ key: String) {
        Keychain.set(try? JSONEncoder().encode(set.sorted()), for: key)
    }
}

extension Keychain {
    /// Keychain items survive deleting the app; UserDefaults don't. On the first launch after a
    /// fresh install, drop whatever an earlier install left behind.
    static func migrateIfFreshInstall() {
        let marker = "installed"
        if !UserDefaults.standard.bool(forKey: marker) {
            removeAll()
            UserDefaults.standard.set(true, forKey: marker)
        }
    }
}
