import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// Decoded thumbnails and images, in memory only (never written to disk).
final class ImageCache {
    static let shared = ImageCache()
    private let cache: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.totalCostLimit = 96 * 1024 * 1024
        return c
    }()

    func image(_ key: String) -> UIImage? { cache.object(forKey: key as NSString) }

    func set(_ image: UIImage, _ key: String) {
        let cost = Int(image.size.width * image.size.height * image.scale * image.scale * 4)
        cache.setObject(image, forKey: key as NSString, cost: cost)
    }

    func removeAll() { cache.removeAllObjects() }
}

/// A file's server-made thumbnail, or an icon for its type.
struct ThumbnailView: View {
    @Environment(AppModel.self) private var model
    let file: VaultFile
    var size: CGFloat = 72

    @State private var image: UIImage?

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 10).fill(Color(.secondarySystemBackground))
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFill()
            } else {
                Image(systemName: FileIcon.symbol(for: file))
                    .font(.system(size: size * 0.38))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .task(id: file.id) {
            guard file.thumbnail else { return }
            let key = "thumb:\(file.id)"
            if let cached = ImageCache.shared.image(key) { image = cached; return }
            if let data = try? await model.api.thumbnail(file.id), let img = UIImage(data: data) {
                ImageCache.shared.set(img, key)
                image = img
            }
        }
    }
}

enum FileIcon {
    static func symbol(for file: VaultFile) -> String {
        if file.isDicom { return "rectangle.stack" }
        if file.isPdf { return "doc.richtext" }
        if file.isImage { return "photo" }
        switch file.fileKind {
        case .report: return "doc.text"
        default: return "doc"
        }
    }
}

/// An inline error with an optional retry.
struct ErrorBanner: View {
    let message: String
    var retry: (() -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
            Text(message).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
            if let retry {
                Button("Retry", action: retry).font(.callout.bold())
            }
        }
        .padding(12)
        .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
    }
}

/// Loading / error / content for a screen that fetches once.
enum Loadable<T> {
    case loading
    case failed(String)
    case loaded(T)

    var value: T? {
        if case .loaded(let v) = self { return v }
        return nil
    }
}

struct Badge: View {
    let text: String
    var tone: Tone = .neutral

    enum Tone {
        case neutral, ok, warn, err

        init(_ s: String?) {
            switch s {
            case "ok": self = .ok
            case "warn": self = .warn
            case "err": self = .err
            default: self = .neutral
            }
        }

        var color: Color {
            switch self {
            case .neutral: return .secondary
            case .ok: return .green
            case .warn: return .orange
            case .err: return .red
            }
        }
    }

    var body: some View {
        Text(text)
            .font(.caption.weight(.semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .foregroundStyle(tone.color)
            .background(tone.color.opacity(0.14), in: Capsule())
    }
}

/// A tiny line chart for lists.
struct Sparkline: View {
    let values: [Double]

    var body: some View {
        GeometryReader { geo in
            if values.count > 1, let lo = values.min(), let hi = values.max() {
                let span = hi - lo == 0 ? 1 : hi - lo
                Path { p in
                    for (i, v) in values.enumerated() {
                        let x = geo.size.width * CGFloat(i) / CGFloat(values.count - 1)
                        let y = geo.size.height * (1 - CGFloat((v - lo) / span))
                        if i == 0 { p.move(to: CGPoint(x: x, y: y)) } else { p.addLine(to: CGPoint(x: x, y: y)) }
                    }
                }
                .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round))
            }
        }
    }
}

extension View {
    /// Shows a simple alert for an error message stored in a binding.
    func errorAlert(_ message: Binding<String?>) -> some View {
        alert("Something went wrong", isPresented: Binding(get: { message.wrappedValue != nil },
                                                          set: { if !$0 { message.wrappedValue = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(message.wrappedValue ?? "")
        }
    }
}

/// Wraps an input in a protected temporary file for upload.
enum UploadFiles {
    static func fromData(_ data: Data, filename: String, contentType: String) throws -> UploadPart {
        let url = SecureFiles.namedTempURL(filename: filename)
        try SecureFiles.write(data, to: url)
        return UploadPart(filename: filename, contentType: contentType, url: url)
    }

    /// A file picked in Files. It is read in place (security-scoped), not copied.
    static func fromPicked(_ url: URL) -> UploadPart {
        UploadPart(filename: url.lastPathComponent, contentType: mimeType(for: url), url: url)
    }

    static func mimeType(for url: URL) -> String {
        if let type = try? url.resourceValues(forKeys: [.contentTypeKey]).contentType, let mime = type.preferredMIMEType {
            return mime
        }
        switch url.pathExtension.lowercased() {
        case "dcm", "dicom": return "application/dicom"
        case "zip": return "application/zip"
        case "pdf": return "application/pdf"
        case "jpg", "jpeg": return "image/jpeg"
        case "png": return "image/png"
        case "heic": return "image/heic"
        default: return "application/octet-stream"
        }
    }

    /// Guesses the kind the Android app and web app would pick for a file.
    static func guessKind(_ part: UploadPart) -> FileKind {
        let name = part.filename.lowercased()
        if part.contentType == "application/dicom" || name.hasSuffix(".dcm") || name.hasSuffix(".dicom") { return .dicom }
        if part.contentType == "application/pdf" { return .report }
        if part.contentType.hasPrefix("image/") { return .image }
        return .other
    }
}
