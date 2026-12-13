import QuickLook
import SwiftUI
import UIKit

/// Full-screen viewer for one file: DICOM (rendered by the server), images, or anything else in
/// Quick Look. Decrypted bytes stay in memory, except for Quick Look, which needs a file: that
/// copy is protected and deleted when the viewer closes.
struct FileViewer: View {
    @Environment(\.dismiss) private var dismiss
    let file: VaultFile
    let siblings: [VaultFile]

    var body: some View {
        NavigationStack {
            Group {
                if file.isDicom {
                    DicomViewer(file: file)
                } else if file.isImage {
                    ImageFileView(file: file)
                } else {
                    QuickLookFileView(file: file)
                }
            }
            .navigationTitle(file.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }
}

struct ImageFileView: View {
    @Environment(AppModel.self) private var model
    let file: VaultFile
    @State private var state: Loadable<UIImage> = .loading

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            switch state {
            case .loading: ProgressView().tint(.white)
            case .failed(let m): ErrorBanner(message: m) { Task { await load() } }.padding()
            case .loaded(let img): ZoomableImage(image: img).ignoresSafeArea(edges: .bottom)
            }
        }
        .task { await load() }
    }

    private func load() async {
        state = .loading
        do {
            let data = try await model.api.content(file.id)
            guard let img = UIImage(data: data) else { state = .failed("This image can't be shown on this device."); return }
            state = .loaded(img)
        } catch {
            state = .failed(model.handle(error) ?? "Couldn't load the image.")
        }
    }
}

/// Pinch to zoom, double-tap to zoom in and out, pan when zoomed.
struct ZoomableImage: UIViewRepresentable {
    let image: UIImage

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.delegate = context.coordinator
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 8
        scroll.showsVerticalScrollIndicator = false
        scroll.showsHorizontalScrollIndicator = false
        scroll.backgroundColor = .black
        let iv = UIImageView(image: image)
        iv.contentMode = .scaleAspectFit
        iv.translatesAutoresizingMaskIntoConstraints = false
        scroll.addSubview(iv)
        NSLayoutConstraint.activate([
            iv.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor),
            iv.heightAnchor.constraint(equalTo: scroll.frameLayoutGuide.heightAnchor),
            iv.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor),
            iv.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor),
            iv.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor),
            iv.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor),
        ])
        context.coordinator.imageView = iv
        let tap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.doubleTap(_:)))
        tap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(tap)
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        context.coordinator.imageView?.image = image
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        weak var imageView: UIImageView?

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { imageView }

        @objc func doubleTap(_ g: UITapGestureRecognizer) {
            guard let scroll = g.view as? UIScrollView else { return }
            if scroll.zoomScale > 1 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let p = g.location(in: imageView)
                let size = CGSize(width: scroll.bounds.width / 3, height: scroll.bounds.height / 3)
                scroll.zoom(to: CGRect(origin: CGPoint(x: p.x - size.width / 2, y: p.y - size.height / 2), size: size), animated: true)
            }
        }
    }
}

/// DICOM rendered on the server with a true window/level (Hounsfield units for CT).
struct DicomViewer: View {
    @Environment(AppModel.self) private var model
    let file: VaultFile

    @State private var rendered: RenderedImage?
    @State private var image: UIImage?
    @State private var center: Double?
    @State private var width: Double?
    @State private var frame = 0
    @State private var adjusting = false
    @State private var dragStart: (Double, Double)?
    @State private var renderTask: Task<Void, Never>?
    @State private var error: String?

    struct Preset: Identifiable {
        let name: String
        let center: Double
        let width: Double
        var id: String { name }
    }

    static let ctPresets = [
        Preset(name: "Soft tissue", center: 40, width: 400),
        Preset(name: "Lung", center: -600, width: 1500),
        Preset(name: "Bone", center: 400, width: 1800),
        Preset(name: "Brain", center: 40, width: 80),
        Preset(name: "Mediastinum", center: 50, width: 350),
        Preset(name: "Liver", center: 60, width: 160),
    ]

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let image {
                if adjusting {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFit()
                        .gesture(windowDrag)
                } else {
                    ZoomableImage(image: image)
                }
            } else if let error {
                ErrorBanner(message: error) { schedule(immediate: true) }.padding()
            } else {
                ProgressView().tint(.white)
            }
            VStack {
                if let r = rendered {
                    HStack {
                        Text("L \(Format.number(r.center, digits: 0))  W \(Format.number(r.width, digits: 0))")
                        if r.frames > 1 { Text("· \(r.frame + 1)/\(r.frames)") }
                        Spacer()
                        if let m = r.modality { Text(m) }
                    }
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.white.opacity(0.85))
                    .padding(.horizontal)
                }
                Spacer()
                if let r = rendered, r.frames > 1 {
                    Slider(value: Binding(get: { Double(frame) }, set: { frame = Int($0.rounded()); schedule() }),
                           in: 0...Double(r.frames - 1), step: 1)
                        .padding(.horizontal)
                }
                if adjusting {
                    Text("Drag up/down for level, left/right for width")
                        .font(.caption)
                        .foregroundStyle(.white.opacity(0.7))
                        .padding(.bottom, 8)
                }
            }
        }
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    adjusting.toggle()
                } label: {
                    Label("Window/level", systemImage: adjusting ? "sun.max.fill" : "sun.max")
                }
                Menu {
                    Button("Default") { center = nil; width = nil; schedule(immediate: true) }
                    if rendered?.modality?.uppercased() == "CT" {
                        ForEach(Self.ctPresets) { p in
                            Button("\(p.name) (\(Format.number(p.center))/\(Format.number(p.width)))") {
                                center = p.center; width = p.width; schedule(immediate: true)
                            }
                        }
                    }
                } label: {
                    Label("Presets", systemImage: "slider.horizontal.3")
                }
            }
        }
        .task { schedule(immediate: true) }
        .onDisappear { renderTask?.cancel() }
    }

    private var windowDrag: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { g in
                guard let r = rendered else { return }
                if dragStart == nil { dragStart = (r.center, r.width) }
                let (c0, w0) = dragStart!
                let range = max((r.max ?? 0) - (r.min ?? 0), 256)
                let step = range / 600
                width = max(1, w0 + Double(g.translation.width) * step)
                center = c0 - Double(g.translation.height) * step
                schedule()
            }
            .onEnded { _ in dragStart = nil }
    }

    /// Asks the server for a new rendering, dropping requests made obsolete by newer ones.
    private func schedule(immediate: Bool = false) {
        renderTask?.cancel()
        let c = center, w = width, f = frame
        renderTask = Task {
            if !immediate { try? await Task.sleep(for: .milliseconds(120)) }
            if Task.isCancelled { return }
            do {
                let r = try await model.api.render(file.id, center: c, width: w, frame: f)
                if Task.isCancelled { return }
                rendered = r
                image = UIImage(data: r.data)
                error = nil
            } catch {
                if Task.isCancelled { return }
                if image == nil { self.error = model.handle(error) ?? "Couldn't render this image." }
            }
        }
    }
}

/// PDFs and other files, shown with Quick Look from a protected temporary copy.
struct QuickLookFileView: View {
    @Environment(AppModel.self) private var model
    let file: VaultFile
    @State private var state: Loadable<URL> = .loading

    var body: some View {
        Group {
            switch state {
            case .loading:
                VStack(spacing: 12) { ProgressView(); Text("Opening \(file.name)…").foregroundStyle(.secondary) }
            case .failed(let m):
                ErrorBanner(message: m) { Task { await load() } }.padding()
            case .loaded(let url):
                QuickLookPreview(url: url).ignoresSafeArea(edges: .bottom)
            }
        }
        .task { await load() }
        .onDisappear {
            if let url = state.value { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
        }
    }

    private func load() async {
        state = .loading
        let url = SecureFiles.namedTempURL(filename: file.name)
        do {
            try await model.api.download(file.id, to: url)
            state = .loaded(url)
        } catch {
            try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
            state = .failed(model.handle(error) ?? "Couldn't open the file.")
        }
    }
}

struct QuickLookPreview: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> QLPreviewController {
        let c = QLPreviewController()
        c.dataSource = context.coordinator
        return c
    }

    func updateUIViewController(_ c: QLPreviewController, context: Context) {
        context.coordinator.url = url
        c.reloadData()
    }

    func makeCoordinator() -> Coordinator { Coordinator(url: url) }

    final class Coordinator: NSObject, QLPreviewControllerDataSource {
        var url: URL
        init(url: URL) { self.url = url }
        func numberOfPreviewItems(in controller: QLPreviewController) -> Int { 1 }
        func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> QLPreviewItem { url as NSURL }
    }
}
