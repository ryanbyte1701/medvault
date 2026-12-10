import Foundation

/// Short-lived files (upload bodies, reports opened in Quick Look, camera photos waiting to upload).
/// Every one is written with complete file protection, so it can't be read while the device is
/// locked, and lives in a folder that is excluded from backups and cleared on launch and sign-out.
enum SecureFiles {
    static var tempDir: URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("medvault", isDirectory: true)
        prepare(dir)
        return dir
    }

    /// Photos from the camera that haven't been uploaded yet; kept until uploaded or discarded.
    static var pendingDir: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("pending-uploads", isDirectory: true)
        prepare(dir)
        return dir
    }

    private static func prepare(_ dir: URL) {
        let fm = FileManager.default
        if !fm.fileExists(atPath: dir.path) {
            try? fm.createDirectory(at: dir, withIntermediateDirectories: true,
                                    attributes: [.protectionKey: FileProtectionType.complete])
        }
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var d = dir
        try? d.setResourceValues(values)
    }

    static func tempURL(ext: String) -> URL {
        tempDir.appendingPathComponent(UUID().uuidString).appendingPathExtension(ext)
    }

    /// A folder per opened file, so Quick Look and the share sheet see the real file name.
    static func namedTempURL(filename: String) -> URL {
        let dir = tempDir.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true,
                                                 attributes: [.protectionKey: FileProtectionType.complete])
        return dir.appendingPathComponent(safeName(filename))
    }

    static func write(_ data: Data, to url: URL) throws {
        try data.write(to: url, options: [.completeFileProtection, .atomic])
    }

    static func clearTemp() {
        try? FileManager.default.removeItem(at: FileManager.default.temporaryDirectory.appendingPathComponent("medvault"))
    }

    static func clearPending() {
        try? FileManager.default.removeItem(at: pendingDir)
    }

    static func safeName(_ name: String) -> String {
        let cleaned = name.components(separatedBy: CharacterSet(charactersIn: "/\\:\0")).joined(separator: "_")
            .trimmingCharacters(in: .whitespaces)
        if cleaned.isEmpty || cleaned.hasPrefix(".") { return "file" + cleaned }
        return String(cleaned.prefix(120))
    }
}
