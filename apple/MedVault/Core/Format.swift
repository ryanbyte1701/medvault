import Foundation

enum Format {
    /// "12.5", "120", never "120.0".
    static func number(_ v: Double, digits: Int = 2) -> String {
        guard v.isFinite else { return "" }
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.maximumFractionDigits = digits
        f.minimumFractionDigits = 0
        f.usesGroupingSeparator = false
        return f.string(from: NSNumber(value: v)) ?? String(v)
    }

    static func bytes(_ n: Int64?) -> String {
        guard let n else { return "" }
        return ByteCountFormatter.string(fromByteCount: n, countStyle: .file)
    }

    private static let isoFull: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static let isoPlain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    private static func local(_ pattern: String) -> DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = .current
        f.dateFormat = pattern
        return f
    }

    private static let localMinute = local("yyyy-MM-dd'T'HH:mm")
    private static let localSecond = local("yyyy-MM-dd'T'HH:mm:ss")
    private static let dayOnly = local("yyyy-MM-dd")

    /// Parses the server's timestamps: full ISO 8601, local "2026-12-09T07:30", or a bare date.
    static func date(_ s: String?) -> Date? {
        guard let s, !s.isEmpty else { return nil }
        if let d = isoFull.date(from: s) ?? isoPlain.date(from: s) { return d }
        if let d = localSecond.date(from: String(s.prefix(19))), s.count >= 19 { return d }
        if let d = localMinute.date(from: String(s.prefix(16))), s.count >= 16 { return d }
        return dayOnly.date(from: String(s.prefix(10)))
    }

    /// "Mar 4, 2025" for a date-only value, kept as typed when it isn't a date.
    static func day(_ s: String?) -> String {
        guard let s, !s.isEmpty else { return "" }
        guard let d = dayOnly.date(from: String(s.prefix(10))) else { return s }
        return d.formatted(date: .abbreviated, time: .omitted)
    }

    static func dateTime(_ s: String?) -> String {
        guard let d = date(s) else { return s ?? "" }
        return d.formatted(date: .abbreviated, time: .shortened)
    }

    static func relative(_ s: String?) -> String {
        guard let d = date(s) else { return s ?? "" }
        return d.formatted(.relative(presentation: .named))
    }

    /// "2026-12-09T07:30" in local time, the format vitals use.
    static func localMinuteString(_ d: Date) -> String { localMinute.string(from: d) }

    static func dayString(_ d: Date) -> String { dayOnly.string(from: d) }
}

/// "very_low" -> "veryLow". The JSON decoder converts snake_case keys, dictionary keys included,
/// so lookups into decoded maps go through this.
func camelKey(_ s: String) -> String {
    let parts = s.split(separator: "_", omittingEmptySubsequences: true)
    guard let first = parts.first else { return s }
    return String(first) + parts.dropFirst().map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined()
}

extension Dictionary where Key == String {
    /// Looks up a snake_case key whether or not the decoder converted it.
    func snake(_ key: String?) -> Value? {
        guard let key else { return nil }
        return self[key] ?? self[camelKey(key)]
    }
}
