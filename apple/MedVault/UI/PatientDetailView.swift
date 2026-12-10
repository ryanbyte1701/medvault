import SwiftUI
import UniformTypeIdentifiers

struct PatientDetailView: View {
    @Environment(AppModel.self) private var model
    let patient: Patient

    enum Tab: String, CaseIterable, Identifiable {
        case scans = "Scans", labs = "Labs", vitals = "Vitals"
        var id: String { rawValue }
    }

    @SceneStorage("patientTab") private var tab: Tab = .scans

    var body: some View {
        VStack(spacing: 0) {
            Picker("Section", selection: $tab) {
                ForEach(Tab.allCases) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            .padding(.horizontal)
            .padding(.vertical, 8)

            switch tab {
            case .scans: ScansTab(patient: patient)
            case .labs: LabsTab(patient: patient)
            case .vitals: VitalsTab(patient: patient)
            }
        }
        .navigationTitle(patient.name)
        .navigationBarTitleDisplayMode(.inline)
        .background(Color(.systemGroupedBackground))
    }
}

struct ScansTab: View {
    @Environment(AppModel.self) private var model
    let patient: Patient

    @State private var state: Loadable<[Study]> = .loading
    @State private var adding = false
    @State private var importing = false
    @State private var importStatus: String?
    @State private var confirmDelete: Study?
    @State private var error: String?

    var body: some View {
        List {
            if let importStatus {
                HStack { ProgressView(); Text(importStatus).font(.callout) }
            }
            switch state {
            case .loading:
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            case .failed(let message):
                ErrorBanner(message: message) { Task { await load() } }
                    .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            case .loaded(let studies):
                if studies.isEmpty {
                    ContentUnavailableView {
                        Label("No scans yet", systemImage: "rectangle.stack.badge.plus")
                    } description: {
                        Text("Add a study and upload its images and report, or import DICOM files or a zipped imaging CD.")
                    }
                    .listRowBackground(Color.clear)
                }
                ForEach(studies) { s in
                    NavigationLink(value: Route.study(s)) { StudyRow(study: s) }
                        .swipeActions {
                            Button(role: .destructive) { confirmDelete = s } label: { Label("Delete", systemImage: "trash") }
                        }
                }
            }
        }
        .refreshable { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button { adding = true } label: { Label("New study", systemImage: "plus") }
                    Button { importing = true } label: { Label("Import DICOM or CD (.zip)", systemImage: "square.and.arrow.down") }
                    Divider()
                    NavigationLink(value: Route.activity(patientId: patient.id, studyId: nil, title: "Activity · \(patient.name)")) {
                        Label("Activity", systemImage: "clock.arrow.circlepath")
                    }
                } label: {
                    Label("More", systemImage: "plus.circle")
                }
            }
        }
        .sheet(isPresented: $adding) {
            AddStudyView(patientId: patient.id) { _ in Task { await load() } }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.data, .zip], allowsMultipleSelection: true) { result in
            if case .success(let urls) = result, !urls.isEmpty { Task { await importFiles(urls) } }
        }
        .confirmationDialog("Delete \(confirmDelete?.title ?? "")?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), titleVisibility: .visible) {
            Button("Delete study and its files", role: .destructive) {
                if let s = confirmDelete { Task { await delete(s) } }
            }
        }
        .errorAlert($error)
        .task(id: model.refreshTick) { await load() }
    }

    private func load() async {
        do {
            let list = try await model.api.studies(patient: patient.id)
            state = .loaded(list.sorted { ($0.studyDate ?? $0.createdAt ?? "") > ($1.studyDate ?? $1.createdAt ?? "") })
        } catch {
            if let message = model.handle(error) { state = .failed(message) }
        }
    }

    private func importFiles(_ urls: [URL]) async {
        importStatus = urls.count == 1 ? "Importing \(urls[0].lastPathComponent)…" : "Importing \(urls.count) files…"
        defer { importStatus = nil }
        do {
            let result = try await model.api.importToPatient(patient.id, parts: urls.map(UploadFiles.fromPicked))
            let n = result.studies?.count ?? 0
            await load()
            if n == 0 { error = "Nothing was imported. Pick DICOM files (.dcm) or a .zip of an imaging CD." }
        } catch {
            self.error = model.handle(error)
        }
    }

    private func delete(_ s: Study) async {
        do {
            try await model.api.deleteStudy(s.id)
            await load()
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct StudyRow: View {
    let study: Study

    var body: some View {
        HStack(spacing: 12) {
            Text(study.modality?.uppercased().prefix(3).description ?? "—")
                .font(.caption.bold())
                .frame(width: 44, height: 44)
                .background(Color.accentColor.opacity(0.16), in: RoundedRectangle(cornerRadius: 10))
                .foregroundStyle(.tint)
            VStack(alignment: .leading, spacing: 2) {
                Text(study.title).font(.headline).lineLimit(2)
                Text([Format.day(study.studyDate), study.facility, files].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }

    private var files: String? {
        guard let n = study.fileCount else { return nil }
        return n == 1 ? "1 file" : "\(n) files"
    }
}

struct AddStudyView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let patientId: String
    let onCreated: (Study) -> Void

    @State private var title = ""
    @State private var modality = ""
    @State private var date = Date()
    @State private var facility = ""
    @State private var details = ""
    @State private var busy = false
    @State private var error: String?

    private static let modalities = ["", "CT", "MR", "XR", "US", "MG", "NM", "PT", "DX", "CR", "OT"]

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Title (e.g. CT chest)", text: $title)
                    Picker("Modality", selection: $modality) {
                        ForEach(Self.modalities, id: \.self) { Text($0.isEmpty ? "Not set" : $0).tag($0) }
                    }
                    DatePicker("Study date", selection: $date, in: ...Date(), displayedComponents: .date)
                    TextField("Facility", text: $facility)
                    TextField("Description", text: $details, axis: .vertical).lineLimit(2...5)
                }
                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationTitle("New study")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else {
                        Button("Add") { Task { await save() } }
                            .disabled(title.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
    }

    private func save() async {
        busy = true
        defer { busy = false }
        do {
            let s = try await model.api.createStudy(patient: patientId, StudyInput(
                title: title.trimmingCharacters(in: .whitespaces),
                modality: modality.isEmpty ? nil : modality,
                studyDate: Format.dayString(date),
                facility: facility.isEmpty ? nil : facility,
                description: details.isEmpty ? nil : details))
            onCreated(s)
            dismiss()
        } catch {
            self.error = model.handle(error)
        }
    }
}
