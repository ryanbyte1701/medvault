import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct StudyView: View {
    @Environment(AppModel.self) private var model
    let study: Study

    @State private var state: Loadable<[VaultFile]> = .loading
    @State private var pending: [URL] = []
    @State private var staged: [UploadPart] = []
    @State private var stagedFromCamera = false
    @State private var showCamera = false
    @State private var showFiles = false
    @State private var photoItems: [PhotosPickerItem] = []
    @State private var uploading: String?
    @State private var opened: VaultFile?
    @State private var confirmDelete: VaultFile?
    @State private var error: String?

    private let columns = [GridItem(.adaptive(minimum: 104), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header

                if let uploading {
                    HStack { ProgressView(); Text(uploading).font(.callout) }
                }

                if !pending.isEmpty { pendingSection }

                switch state {
                case .loading:
                    HStack { Spacer(); ProgressView(); Spacer() }.padding(.top, 40)
                case .failed(let message):
                    ErrorBanner(message: message) { Task { await load() } }
                case .loaded(let files):
                    if files.isEmpty {
                        ContentUnavailableView("No files yet", systemImage: "doc.badge.plus",
                                               description: Text("Photograph report pages or a CD cover, or add images, PDFs and DICOM files."))
                    } else {
                        ForEach(groups(files)) { group in
                            Text(group.title).font(.headline).padding(.top, 4)
                            LazyVGrid(columns: columns, spacing: 12) {
                                ForEach(group.files) { f in
                                    Button { opened = f } label: { FileTile(file: f) }
                                        .buttonStyle(.plain)
                                        .contextMenu {
                                            Button(role: .destructive) { confirmDelete = f } label: { Label("Delete", systemImage: "trash") }
                                        }
                                }
                            }
                        }
                    }
                }
            }
            .padding()
        }
        .background(Color(.systemGroupedBackground))
        .navigationTitle(study.title)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if UIImagePickerController.isSourceTypeAvailable(.camera) {
                        Button { showCamera = true } label: { Label("Take photo", systemImage: "camera") }
                    }
                    PhotosPicker(selection: $photoItems, maxSelectionCount: 30, matching: .images) {
                        Label("Photo library", systemImage: "photo.on.rectangle")
                    }
                    Button { showFiles = true } label: { Label("Files", systemImage: "folder") }
                    Divider()
                    NavigationLink(value: Route.activity(patientId: nil, studyId: study.id, title: "Activity · \(study.title)")) {
                        Label("Activity", systemImage: "clock.arrow.circlepath")
                    }
                } label: {
                    Label("Add", systemImage: "plus")
                }
            }
        }
        .fullScreenCover(isPresented: $showCamera) {
            CameraPicker { data in
                showCamera = false
                if let data { Task { await captured(data) } }
            }
            .ignoresSafeArea()
        }
        .fileImporter(isPresented: $showFiles, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            if case .success(let urls) = result, !urls.isEmpty {
                Task { await stage(urls.map(UploadFiles.fromPicked), fromCamera: false) }
            }
        }
        .onChange(of: photoItems) { _, items in
            guard !items.isEmpty else { return }
            Task { await stagePhotos(items) }
        }
        .sheet(isPresented: Binding(get: { !staged.isEmpty }, set: { if !$0 { discardStaged() } })) {
            UploadSheet(parts: staged) { kind in
                let parts = staged
                staged = []
                Task { await upload(parts, kind: kind) }
            }
            .presentationDetents([.medium])
        }
        .fullScreenCover(item: $opened) { file in
            FileViewer(file: file, siblings: state.value ?? [])
        }
        .confirmationDialog("Delete \(confirmDelete?.name ?? "")?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), titleVisibility: .visible) {
            Button("Delete file", role: .destructive) {
                if let f = confirmDelete { Task { await delete(f) } }
            }
        }
        .errorAlert($error)
        .task(id: model.refreshTick) {
            pending = PendingUploads.list(study: study.id)
            await load()
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if let m = study.modality, !m.isEmpty { Badge(text: m.uppercased()) }
                if let d = study.studyDate { Text(Format.day(d)).foregroundStyle(.secondary) }
            }
            if let f = study.facility, !f.isEmpty { Label(f, systemImage: "building.2").foregroundStyle(.secondary) }
            if let d = study.description, !d.isEmpty { Text(d).font(.callout) }
        }
    }

    private var pendingSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Waiting to upload", systemImage: "icloud.and.arrow.up").font(.headline)
            Text("These camera photos are stored encrypted on this device until they upload.")
                .font(.caption).foregroundStyle(.secondary)
            ForEach(pending, id: \.self) { url in
                HStack {
                    Image(systemName: "photo")
                    Text(url.lastPathComponent).font(.callout).lineLimit(1)
                    Spacer()
                    Button("Retry") { Task { await retry(url) } }
                    Button(role: .destructive) {
                        PendingUploads.discard(url)
                        pending = PendingUploads.list(study: study.id)
                    } label: { Image(systemName: "trash") }
                }
            }
        }
        .padding()
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 12))
    }

    private struct FileGroup: Identifiable {
        let title: String
        let files: [VaultFile]
        var id: String { title }
    }

    private func groups(_ files: [VaultFile]) -> [FileGroup] {
        let order: [(FileKind, String)] = [(.report, "Reports"), (.dicom, "DICOM"), (.image, "Images"), (.other, "Other files")]
        return order.compactMap { kind, title in
            let items = files.filter { $0.fileKind == kind }
            return items.isEmpty ? nil : FileGroup(title: title, files: items)
        }
    }

    private func load() async {
        do {
            state = .loaded(try await model.api.files(study: study.id))
        } catch {
            if let message = model.handle(error) { state = .failed(message) }
        }
    }

    private func stagePhotos(_ items: [PhotosPickerItem]) async {
        var parts: [UploadPart] = []
        for (i, item) in items.enumerated() {
            guard let data = try? await item.loadTransferable(type: Data.self) else { continue }
            let type = item.supportedContentTypes.first { $0.conforms(to: .image) } ?? .jpeg
            let ext = type.preferredFilenameExtension ?? "jpg"
            let name = "photo-\(Format.dayString(Date()))-\(i + 1).\(ext)"
            if let part = try? UploadFiles.fromData(data, filename: name, contentType: type.preferredMIMEType ?? "image/jpeg") {
                parts.append(part)
            }
        }
        photoItems = []
        await stage(parts, fromCamera: false)
    }

    /// Shows the upload sheet once the picker that produced the files has finished closing.
    private func stage(_ parts: [UploadPart], fromCamera: Bool) async {
        guard !parts.isEmpty else { return }
        try? await Task.sleep(for: .milliseconds(450))
        stagedFromCamera = fromCamera
        staged = parts
    }

    private func captured(_ jpeg: Data) async {
        do {
            let url = try PendingUploads.add(jpeg, study: study.id)
            pending = PendingUploads.list(study: study.id)
            await stage([UploadPart(filename: url.lastPathComponent, contentType: "image/jpeg", url: url)], fromCamera: true)
        } catch {
            self.error = "Couldn't keep the photo: \(error.localizedDescription)"
        }
    }

    private func discardStaged() {
        // Photos from the camera stay in "Waiting to upload"; everything else was a temporary copy.
        if !stagedFromCamera {
            for p in staged where p.url.path.hasPrefix(SecureFiles.tempDir.path) { try? FileManager.default.removeItem(at: p.url) }
        }
        staged = []
    }

    private func upload(_ parts: [UploadPart], kind: FileKind?) async {
        uploading = parts.count == 1 ? "Uploading \(parts[0].filename)…" : "Uploading \(parts.count) files…"
        defer { uploading = nil }
        do {
            // "Automatic" uploads each kind as its own batch.
            var batches: [(FileKind, [UploadPart])] = []
            if let kind {
                batches = [(kind, parts)]
            } else {
                for (k, group) in Dictionary(grouping: parts, by: { UploadFiles.guessKind($0) }) { batches.append((k, group)) }
            }
            var duplicates = 0
            for (k, batch) in batches {
                let files = try await model.api.uploadFiles(study: study.id, parts: batch, kind: k)
                duplicates += files.filter { $0.duplicate == true }.count
            }
            for p in parts {
                if PendingUploads.contains(p.url) { PendingUploads.discard(p.url) }
                else if p.url.path.hasPrefix(SecureFiles.tempDir.path) { try? FileManager.default.removeItem(at: p.url) }
            }
            pending = PendingUploads.list(study: study.id)
            await load()
            if duplicates > 0 { error = duplicates == 1 ? "1 file was already in this study." : "\(duplicates) files were already in this study." }
        } catch {
            pending = PendingUploads.list(study: study.id)
            self.error = model.handle(error)
        }
    }

    private func retry(_ url: URL) async {
        await upload([UploadPart(filename: url.lastPathComponent, contentType: "image/jpeg", url: url)], kind: .report)
    }

    private func delete(_ f: VaultFile) async {
        do {
            try await model.api.deleteFile(f.id)
            await load()
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct FileTile: View {
    let file: VaultFile

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ThumbnailView(file: file, size: 104)
            Text(file.name).font(.caption).lineLimit(2).frame(width: 104, alignment: .leading)
            Text(Format.bytes(file.sizeBytes)).font(.caption2).foregroundStyle(.secondary)
        }
    }
}

struct UploadSheet: View {
    @Environment(\.dismiss) private var dismiss
    let parts: [UploadPart]
    let onUpload: (FileKind?) -> Void

    @State private var kind: FileKind?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach(parts.prefix(5), id: \.url) { p in
                        Label(p.filename, systemImage: "doc").lineLimit(1)
                    }
                    if parts.count > 5 { Text("and \(parts.count - 5) more").foregroundStyle(.secondary) }
                }
                Section {
                    Picker("Kind", selection: $kind) {
                        Text("Automatic").tag(FileKind?.none)
                        ForEach(FileKind.allCases) { Text($0.label).tag(FileKind?.some($0)) }
                    }
                } footer: {
                    Text("Automatic tags PDFs as reports, pictures as images and .dcm files as DICOM.")
                }
            }
            .navigationTitle(parts.count == 1 ? "Upload 1 file" : "Upload \(parts.count) files")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Upload") { onUpload(kind) } }
            }
        }
    }
}

/// Camera photos are encrypted at rest (complete file protection) from the moment they're taken,
/// and kept per study until they upload or are discarded.
enum PendingUploads {
    private static func dir(_ study: String) -> URL {
        SecureFiles.pendingDir.appendingPathComponent(SecureFiles.safeName(study), isDirectory: true)
    }

    static func add(_ jpeg: Data, study: String) throws -> URL {
        let d = dir(study)
        try FileManager.default.createDirectory(at: d, withIntermediateDirectories: true,
                                                attributes: [.protectionKey: FileProtectionType.complete])
        let f = DateFormatter()
        f.dateFormat = "yyyyMMdd-HHmmss"
        let url = d.appendingPathComponent("camera-\(f.string(from: Date())).jpg")
        try SecureFiles.write(jpeg, to: url)
        return url
    }

    static func list(study: String) -> [URL] {
        ((try? FileManager.default.contentsOfDirectory(at: dir(study), includingPropertiesForKeys: nil)) ?? [])
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    static func contains(_ url: URL) -> Bool { url.path.hasPrefix(SecureFiles.pendingDir.path) }

    static func discard(_ url: URL) { try? FileManager.default.removeItem(at: url) }
}

/// The system camera. The photo comes back in memory and is written only as a protected file.
struct CameraPicker: UIViewControllerRepresentable {
    let onDone: (Data?) -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onDone: onDone) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let onDone: (Data?) -> Void
        init(onDone: @escaping (Data?) -> Void) { self.onDone = onDone }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            let image = info[.originalImage] as? UIImage
            onDone(image?.jpegData(compressionQuality: 0.9))
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            onDone(nil)
        }
    }
}
