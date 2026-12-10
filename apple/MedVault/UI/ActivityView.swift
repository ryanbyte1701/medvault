import SwiftUI

/// The server's activity log: who signed in, uploaded, edited, deleted, viewed or downloaded
/// what, and when. Newest first, with older pages loaded on scroll.
struct ActivityView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let patientId: String?
    let studyId: String?
    let title: String

    @State private var entries: [ActivityEntry] = []
    @State private var nextBefore: Int64?
    @State private var loading = false
    @State private var error: String?
    @State private var done = false

    var body: some View {
        List {
            if let error {
                ErrorBanner(message: error) { Task { await load(reset: true) } }
                    .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            }
            if entries.isEmpty && !loading && error == nil {
                ContentUnavailableView("No activity yet", systemImage: "clock")
                    .listRowBackground(Color.clear)
            }
            ForEach(entries) { e in
                ActivityRow(entry: e, showPatient: patientId == nil && studyId == nil)
                    .onAppear {
                        if e.id == entries.last?.id && !done { Task { await load(reset: false) } }
                    }
            }
            if loading {
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load(reset: true) }
        .toolbar {
            if patientId == nil && studyId == nil {
                ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } }
            }
        }
        .task { await load(reset: true) }
    }

    private func load(reset: Bool) async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let page = try await model.api.activity(patient: patientId, study: studyId, before: reset ? nil : nextBefore)
            let new = page.entries ?? []
            entries = reset ? new : entries + new.filter { n in !entries.contains { $0.id == n.id } }
            nextBefore = page.nextBefore
            done = page.nextBefore == nil || new.isEmpty
            error = nil
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct ActivityRow: View {
    let entry: ActivityEntry
    let showPatient: Bool

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon)
                .foregroundStyle(entry.failed ? .red : Color.accentColor)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(entry.label?.isEmpty == false ? entry.label! : entry.action)
                    .font(.subheadline.weight(.medium))
                if let what = subject { Text(what).font(.subheadline).lineLimit(2) }
                Text(meta).font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }

    private var subject: String? {
        var parts: [String] = []
        if showPatient, let p = entry.patientName { parts.append(p) }
        if let s = entry.studyTitle { parts.append(s) }
        if let f = entry.detail("filename") { parts.append(f) }
        return parts.isEmpty ? nil : parts.joined(separator: " › ")
    }

    private var meta: String {
        let client: String
        switch entry.client ?? "" {
        case "android": client = "Android app"
        case "ios": client = "iPhone/iPad app"
        case "web": client = "Web"
        case "api": client = "API"
        case let other: client = other
        }
        return [Format.dateTime(entry.at), entry.username ?? "", client].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var icon: String {
        if entry.failed { return "exclamationmark.octagon" }
        let a = entry.action
        if a.hasPrefix("auth.") { return "person.badge.key" }
        if a.contains("delete") { return "trash" }
        if a.contains("upload") || a.contains("import") || a.contains("create") { return "square.and.arrow.up" }
        if a.contains("download") { return "square.and.arrow.down" }
        if a.contains("view") { return "eye" }
        if a.contains("update") || a.contains("edit") { return "pencil" }
        if a.hasPrefix("vault.") || a.hasPrefix("backup") { return "lock.shield" }
        return "clock"
    }
}
