import SwiftUI

/// Screens pushed inside a patient's navigation stack.
enum Route: Hashable {
    case study(Study)
    case labTrend(patientId: String, analyte: LabAnalyte)
    case labReport(LabReport)
    case activity(patientId: String?, studyId: String?, title: String)
}

struct MainView: View {
    @Environment(AppModel.self) private var model
    @State private var selection: Patient?
    @State private var path = NavigationPath()
    @State private var showSettings = false
    @State private var showActivity = false

    var body: some View {
        NavigationSplitView {
            PatientsView(selection: $selection, showSettings: $showSettings, showActivity: $showActivity)
        } detail: {
            NavigationStack(path: $path) {
                Group {
                    if let selection {
                        PatientDetailView(patient: selection)
                            .id(selection.id)
                    } else {
                        ContentUnavailableView("Choose a patient", systemImage: "person.2",
                                               description: Text("Scans, labs and vitals for each person in your vault."))
                    }
                }
                .navigationDestination(for: Route.self) { route in
                    switch route {
                    case .study(let study): StudyView(study: study)
                    case .labTrend(let pid, let analyte): LabTrendView(patientId: pid, analyte: analyte)
                    case .labReport(let report): LabReviewView(reportId: report.id, patientId: report.patientId)
                    case .activity(let pid, let sid, let title): ActivityView(patientId: pid, studyId: sid, title: title)
                    }
                }
            }
        }
        .onChange(of: selection) { _, _ in path = NavigationPath() }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .sheet(isPresented: $showActivity) {
            NavigationStack { ActivityView(patientId: nil, studyId: nil, title: "Recent activity") }
        }
    }
}

struct PatientsView: View {
    @Environment(AppModel.self) private var model
    @Binding var selection: Patient?
    @Binding var showSettings: Bool
    @Binding var showActivity: Bool

    @State private var state: Loadable<[Patient]> = .loading
    @State private var query = ""
    @State private var adding = false
    @State private var confirmDelete: Patient?
    @State private var error: String?

    private var filtered: [Patient] {
        let all = state.value ?? []
        let q = query.trimmingCharacters(in: .whitespaces).lowercased()
        guard !q.isEmpty else { return all }
        return all.filter { $0.name.lowercased().contains(q) || ($0.mrn ?? "").lowercased().contains(q) }
    }

    var body: some View {
        List(selection: $selection) {
            switch state {
            case .loading:
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            case .failed(let message):
                ErrorBanner(message: message) { Task { await load() } }
                    .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            case .loaded(let patients):
                if patients.isEmpty {
                    ContentUnavailableView {
                        Label("No patients yet", systemImage: "person.crop.circle.badge.plus")
                    } description: {
                        Text("Add yourself or a family member to start keeping scans, labs and vitals.")
                    } actions: {
                        Button("Add patient") { adding = true }.buttonStyle(.borderedProminent)
                    }
                    .listRowBackground(Color.clear)
                }
                ForEach(filtered) { p in
                    NavigationLink(value: p) { PatientRow(patient: p) }
                        .swipeActions {
                            Button(role: .destructive) { confirmDelete = p } label: { Label("Delete", systemImage: "trash") }
                        }
                }
            }
        }
        .navigationTitle("Patients")
        .searchable(text: $query, prompt: "Search patients")
        .refreshable { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { showSettings = true } label: { Label("Settings", systemImage: "gearshape") }
            }
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button { showActivity = true } label: { Label("Activity", systemImage: "clock.arrow.circlepath") }
                Button { adding = true } label: { Label("Add patient", systemImage: "plus") }
            }
        }
        .sheet(isPresented: $adding) {
            AddPatientView { created in
                if case .loaded(var list) = state {
                    list.append(created)
                    list.sort { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
                    state = .loaded(list)
                }
                selection = created
            }
        }
        .confirmationDialog("Delete \(confirmDelete?.name ?? "")?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), titleVisibility: .visible) {
            Button("Delete patient and all their records", role: .destructive) {
                if let p = confirmDelete { Task { await delete(p) } }
            }
        } message: {
            Text("Every study, file, lab report and vital reading of this patient is deleted from the server.")
        }
        .errorAlert($error)
        .task(id: model.refreshTick) { await load() }
    }

    private func load() async {
        do {
            let list = try await model.api.patients()
            state = .loaded(list)
            if let s = selection { selection = list.first { $0.id == s.id } }
        } catch {
            if let message = model.handle(error) { state = .failed(message) }
        }
    }

    private func delete(_ p: Patient) async {
        do {
            try await model.api.deletePatient(p.id)
            if selection?.id == p.id { selection = nil }
            await load()
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct PatientRow: View {
    let patient: Patient

    var body: some View {
        HStack(spacing: 12) {
            Text(initials)
                .font(.headline)
                .frame(width: 42, height: 42)
                .background(Color.accentColor.opacity(0.18), in: Circle())
                .foregroundStyle(.tint)
            VStack(alignment: .leading, spacing: 2) {
                Text(patient.name).font(.headline)
                Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }

    private var initials: String {
        patient.name.split(separator: " ").prefix(2).compactMap { $0.first.map(String.init) }.joined().uppercased()
    }

    private var subtitle: String {
        var parts: [String] = []
        if let dob = patient.dateOfBirth, !dob.isEmpty { parts.append("Born \(Format.day(dob))") }
        parts.append(patient.scans == 1 ? "1 scan" : "\(patient.scans) scans")
        if patient.labs > 0 { parts.append(patient.labs == 1 ? "1 lab report" : "\(patient.labs) lab reports") }
        return parts.joined(separator: " · ")
    }
}

struct AddPatientView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let onCreated: (Patient) -> Void

    @State private var name = ""
    @State private var hasBirthday = false
    @State private var birthday = Date()
    @State private var sex = ""
    @State private var mrn = ""
    @State private var notes = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name", text: $name).textContentType(.name)
                    Toggle("Date of birth", isOn: $hasBirthday)
                    if hasBirthday {
                        DatePicker("Born", selection: $birthday, in: ...Date(), displayedComponents: .date)
                    }
                    Picker("Sex", selection: $sex) {
                        Text("Not set").tag("")
                        Text("Female").tag("F")
                        Text("Male").tag("M")
                        Text("X").tag("X")
                    }
                    TextField("Medical record number (optional)", text: $mrn)
                    TextField("Notes", text: $notes, axis: .vertical).lineLimit(2...5)
                }
                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationTitle("New patient")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else {
                        Button("Add") { Task { await save() } }
                            .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
    }

    private func save() async {
        busy = true
        defer { busy = false }
        do {
            let p = try await model.api.createPatient(PatientInput(
                name: name.trimmingCharacters(in: .whitespaces),
                dateOfBirth: hasBirthday ? Format.dayString(birthday) : nil,
                sex: sex.isEmpty ? nil : sex,
                mrn: mrn.isEmpty ? nil : mrn,
                notes: notes.isEmpty ? nil : notes))
            onCreated(p)
            dismiss()
        } catch {
            self.error = model.handle(error)
        }
    }
}
