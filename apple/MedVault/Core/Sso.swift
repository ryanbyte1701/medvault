import CryptoKit
import Foundation
import Security

/// PKCE (RFC 7636) helpers for single sign-on.
enum Pkce {
    /// 32 random bytes as base64url: 43 URL-safe characters.
    static func randomToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        precondition(status == errSecSuccess, "No secure random numbers")
        return base64url(Data(bytes))
    }

    static func challenge(_ verifier: String) -> String {
        base64url(Data(SHA256.hash(data: Data(verifier.utf8))))
    }

    static func base64url(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}

/// What came back to medvault://sso. Only the ticket and state are used: an error text from the
/// link is never shown, because any page could open the link with words of its choosing.
enum SsoResult: Equatable {
    case ticket(String, state: String?)
    /// The user pressed Cancel on the server's confirmation page.
    case cancelled(state: String?)
    case failed(state: String?)

    static let scheme = "medvault"
    static let redirect = "medvault://sso"

    var state: String? {
        switch self {
        case .ticket(_, let s), .cancelled(let s), .failed(let s): return s
        }
    }

    static func parse(_ url: URL) -> SsoResult? {
        guard url.scheme?.lowercased() == scheme, url.host?.lowercased() == "sso",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems else {
            return url.scheme?.lowercased() == scheme && url.host?.lowercased() == "sso" ? .failed(state: nil) : nil
        }
        func q(_ name: String) -> String? { items.first { $0.name == name }?.value }
        let state = q("state")
        if let t = q("ticket"), !t.isEmpty { return .ticket(t, state: state) }
        return q("error") == "cancelled" ? .cancelled(state: state) : .failed(state: state)
    }
}
