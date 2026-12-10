import CFNetwork
import CryptoKit
import Foundation
import Security

/// Refused before any byte is sent: the connection would be unencrypted and isn't allowed.
struct InsecureConnectionError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

/// The server's certificate isn't trusted by iOS and hasn't been approved for this server.
struct UntrustedCertificateError: LocalizedError, Identifiable, Hashable {
    let fingerprint: String
    let subject: String
    let host: String
    let port: Int

    var id: String { pinKey }
    var pinKey: String { CertPins.key(host: host, port: port, fingerprint: fingerprint) }
    var errorDescription: String? { "The server's certificate isn't trusted by this device." }
}

/// Approved self-signed certificates, stored per server as "host:port SHA256".
enum CertPins {
    static func key(host: String, port: Int, fingerprint: String) -> String {
        "\(host.lowercased()):\(port) \(fingerprint)"
    }

    static func fingerprint(_ certificate: SecCertificate) -> String {
        let der = SecCertificateCopyData(certificate) as Data
        return SHA256.hash(data: der).map { String(format: "%02X", $0) }.joined(separator: ":")
    }
}

enum PrivateAddress {
    /// Loopback, RFC 1918, link-local, CGNAT/Tailscale (100.64/10) and IPv6 ULA (fc00::/7).
    static func isPrivate(_ ip: String) -> Bool {
        var v4 = in_addr()
        if inet_pton(AF_INET, ip, &v4) == 1 {
            let b = withUnsafeBytes(of: &v4) { Array($0) }
            switch (b[0], b[1]) {
            case (10, _), (127, _): return true
            case (172, 16...31), (192, 168), (169, 254): return true
            case (100, 64...127): return true
            default: return false
            }
        }
        var v6 = in6_addr()
        let bare = ip.split(separator: "%").first.map(String.init) ?? ip
        if inet_pton(AF_INET6, bare, &v6) == 1 {
            let b = withUnsafeBytes(of: &v6) { Array($0) }
            if b[0..<15].allSatisfy({ $0 == 0 }) && b[15] == 1 { return true }       // ::1
            if b[0] & 0xFE == 0xFC { return true }                                   // fc00::/7
            if b[0] == 0xFE && b[1] & 0xC0 == 0x80 { return true }                   // fe80::/10
            if b[0..<10].allSatisfy({ $0 == 0 }) && b[10] == 0xFF && b[11] == 0xFF { // ::ffff:a.b.c.d
                return isPrivate("\(b[12]).\(b[13]).\(b[14]).\(b[15])")
            }
            return false
        }
        return false
    }

    /// Every address the host name resolves to (or the literal itself).
    static func resolve(_ host: String) -> [String] {
        var hints = addrinfo()
        hints.ai_socktype = SOCK_STREAM
        var res: UnsafeMutablePointer<addrinfo>?
        guard getaddrinfo(host, nil, &hints, &res) == 0, let first = res else { return [] }
        defer { freeaddrinfo(first) }
        var out: [String] = []
        var p: UnsafeMutablePointer<addrinfo>? = first
        while let ai = p {
            var buf = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            if getnameinfo(ai.pointee.ai_addr, ai.pointee.ai_addrlen, &buf, socklen_t(buf.count), nil, 0, NI_NUMERICHOST) == 0 {
                out.append(String(cString: buf))
            }
            p = ai.pointee.ai_next
        }
        return out
    }

    /// True when the system would send a request for this URL through a proxy.
    static func usesProxy(_ url: URL) -> Bool {
        guard let settings = CFNetworkCopySystemProxySettings()?.takeRetainedValue() else { return false }
        let proxies = CFNetworkCopyProxiesForURL(url as CFURL, settings).takeRetainedValue() as? [[String: Any]] ?? []
        return proxies.contains { ($0[kCFProxyTypeKey as String] as? String) != (kCFProxyTypeNone as String) }
    }
}

/// The app's rule for plain http, checked before each request: only for a server the user allowed,
/// only directly (no proxy) to private addresses, and never with the vault key.
enum CleartextPolicy {
    static func check(_ url: URL, sensitive: Bool, allowed: (String) -> Bool) throws {
        guard url.scheme?.lowercased() == "http" else { return }
        if sensitive {
            throw InsecureConnectionError(message: "The vault key is never sent over unencrypted http. Use an https address.")
        }
        guard let host = url.host, allowed(host) else {
            throw InsecureConnectionError(message: "This address uses unencrypted http. Use https, or allow http on your local network on the sign-in screen.")
        }
        let addresses = PrivateAddress.resolve(host)
        if addresses.isEmpty || !addresses.allSatisfy(PrivateAddress.isPrivate) || PrivateAddress.usesProxy(url) {
            throw InsecureConnectionError(message: "Unencrypted http is only allowed to addresses on your local network.")
        }
    }
}
