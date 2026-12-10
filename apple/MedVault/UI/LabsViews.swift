import Charts
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// LabsVault: every lab test with its latest value, flag and a sparkline, plus report upload.
struct LabsTab: View {
    @Environment(AppModel.self) private var model
    let patient: Patient

    @State private var analytes: Loadable<[LabAnalyte]> = .loading
    @State private var drafts: [LabReport] = []
    @State private var uploading = false
    @State private var showFiles = false
    @State private var photo: PhotosPickerItem?
    @State private var reviewing: LabReport?
    @State private var unavailable = false
    @State private var error: String?

    var body: some View {
        List {
            if uploading {
                HStack { ProgressView(); Text("Reading the report…").font(.callout) }
            }
            if !drafts.isEmpty {
                Section("Waiting for review") {
                    ForEach(drafts) { d in
                        NavigationLink(value: Route.labReport(d)) {
                            VStack(alignment: .leading) {
                                Text(d.labName ?? d.lab ?? d.filename ?? "Lab report").font(.headline)
                                Text([Format.day(d.collected), d.resultCount.map { "\($0) results" }].compactMap { $0 }
                                    .filter { !$0.isEmpty }.joined(separator: " · "))
                                    .font(.subheadline).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            switch analytes {
            case .loading:
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            case .failed(let message):
                ErrorBanner(message: message) { Task { await load() } }
                    .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            case .loaded(let list):
                if unavailable {
                    ContentUnavailableView("Labs aren't available", systemImage: "testtube.2",
                                           description: Text("This server doesn't have LabsVault yet. Update MedVault on the server."))
                        .listRowBackground(Color.clear)
                } else if list.isEmpty && drafts.isEmpty {
                    ContentUnavailableView {
                        Label("No lab results yet", systemImage: "testtube.2")
                    } description: {
                        Text("Upload a Labcorp, Quest or Sonora Quest report (PDF or photo). You'll check every value before it's saved.")
                    }
                    .listRowBackground(Color.clear)
                }
                ForEach(panels(list), id: \.self) { panel in
                    Section(panel) {
                        ForEach(list.filter { ($0.panel ?? "Other") == panel }) { a in
                            NavigationLink(value: Route.labTrend(patientId: patient.id, analyte: a)) { AnalyteRow(analyte: a) }
                        }
                    }
                }
            }
        }
        .refreshable { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button { showFiles = true } label: { Label("Upload report PDF", systemImage: "doc.badge.plus") }
                    PhotosPicker(selection: $photo, matching: .images) {
                        Label("Photo of a report", systemImage: "photo")
                    }
                } label: {
                    Label("Upload lab report", systemImage: "plus")
                }
                .disabled(unavailable)
            }
        }
        .fileImporter(isPresented: $showFiles, allowedContentTypes: [.pdf, .image]) { result in
            if case .success(let url) = result { Task { await upload(UploadFiles.fromPicked(url)) } }
        }
        .onChange(of: photo) { _, item in
            guard let item else { return }
            Task {
                photo = nil
                guard let data = try? await item.loadTransferable(type: Data.self) else { return }
                let type = item.supportedContentTypes.first { $0.conforms(to: .image) } ?? .jpeg
                if let part = try? UploadFiles.fromData(data, filename: "lab-report.\(type.preferredFilenameExtension ?? "jpg")",
                                                        contentType: type.preferredMIMEType ?? "image/jpeg") {
                    await upload(part)
                }
            }
        }
        .navigationDestination(item: $reviewing) { r in
            LabReviewView(reportId: r.id, patientId: r.patientId)
        }
        .errorAlert($error)
        .task(id: model.refreshTick) { await load() }
    }

    private func panels(_ list: [LabAnalyte]) -> [String] {
        var seen: [String] = []
        for a in list where !seen.contains(a.panel ?? "Other") { seen.append(a.panel ?? "Other") }
        return seen
    }

    private func load() async {
        do {
            async let a = model.api.labAnalytes(patient: patient.id)
            async let r = model.api.labReports(patient: patient.id)
            let (list, reports) = try await (a, r)
            drafts = reports.filter(\.isDraft)
            unavailable = false
            analytes = .loaded(list)
        } catch let e as APIError where e.isNotFound {
            unavailable = true
            analytes = .loaded([])
        } catch {
            if let message = model.handle(error) { analytes = .failed(message) }
        }
    }

    private func upload(_ part: UploadPart) async {
        uploading = true
        defer {
            uploading = false
            if part.url.path.hasPrefix(SecureFiles.tempDir.path) { try? FileManager.default.removeItem(at: part.url) }
        }
        do {
            let draft = try await model.api.uploadLabReport(patient: patient.id, part: part)
            await load()
            reviewing = draft
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct AnalyteRow: View {
    let analyte: LabAnalyte

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(analyte.name).font(.body.weight(.medium))
                Text(Format.day(analyte.latest.date)).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Sparkline(values: analyte.sparkValues).frame(width: 60, height: 22)
            VStack(alignment: .trailing, spacing: 2) {
                HStack(spacing: 4) {
                    Text(analyte.latest.value ?? "").font(.body.monospacedDigit().weight(.semibold))
                    if let f = LabFlag(analyte.latest.flag) { Text(f.arrow).foregroundStyle(f.color).font(.caption.bold()) }
                }
                Text(analyte.latest.unit ?? analyte.unit ?? "").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

/// High/low/abnormal flags as the server writes them (H, L, A, HH, LL, ...).
struct LabFlag {
    let raw: String

    init?(_ flag: String?) {
        guard let f = flag?.trimmingCharacters(in: .whitespaces).uppercased(), !f.isEmpty, f != "N" else { return nil }
        raw = f
    }

    var high: Bool { raw.hasPrefix("H") || raw == ">" }
    var low: Bool { raw.hasPrefix("L") || raw == "<" }
    var arrow: String { high ? "▲" : low ? "▼" : "!" }
    var color: Color { raw.count > 1 || raw.contains("C") ? .red : .orange }
}

struct LabTrendView: View {
    @Environment(AppModel.self) private var model
    let patientId: String
    let analyte: LabAnalyte

    @State private var state: Loadable<LabSeries> = .loading

    private struct Point: Identifiable {
        let id: Int
        let date: Date
        let value: Double
        let flag: LabFlag?
    }

    var body: some View {
        List {
            switch state {
            case .loading:
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            case .failed(let m):
                ErrorBanner(message: m) { Task { await load() } }.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            case .loaded(let series):
                let points = (series.points ?? []).enumerated().compactMap { i, p -> Point? in
                    guard let d = Format.date(p.date), let v = p.valueNum else { return nil }
                    return Point(id: i, date: d, value: v, flag: LabFlag(p.flag))
                }.sorted { $0.date < $1.date }
                let latest = (series.points ?? []).last { $0.refLow != nil || $0.refHigh != nil }
                if points.count >= 1 {
                    Section {
                        Chart {
                            if let lo = latest?.refLow, let hi = latest?.refHigh, let first = points.first, let last = points.last {
                                RectangleMark(xStart: .value("From", first.date), xEnd: .value("To", last.date),
                                              yStart: .value("Low", lo), yEnd: .value("High", hi))
                                    .foregroundStyle(Color.green.opacity(0.12))
                            }
                            ForEach(points) { p in
                                LineMark(x: .value("Date", p.date), y: .value(series.name, p.value))
                                    .interpolationMethod(.monotone)
                                PointMark(x: .value("Date", p.date), y: .value(series.name, p.value))
                                    .foregroundStyle(p.flag.map { $0.color } ?? Color.accentColor)
                                    .symbolSize(p.flag == nil ? 30 : 60)
                            }
                        }
                        .chartYScale(domain: .automatic(includesZero: false))
                        .frame(height: 220)
                        .padding(.vertical, 8)
                    } footer: {
                        if let lo = latest?.refLow, let hi = latest?.refHigh {
                            Text("Shaded: reference range \(Format.number(lo))–\(Format.number(hi)) \(latest?.unit ?? "")")
                        } else if let t = latest?.refText {
                            Text("Reference: \(t)")
                        }
                    }
                }
                Section("Results") {
                    ForEach(Array((series.points ?? []).reversed().enumerated()), id: \.offset) { _, p in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(Format.day(p.date))
                                if let lab = p.labName { Text(lab).font(.caption).foregroundStyle(.secondary) }
                            }
                            Spacer()
                            if let f = LabFlag(p.flag) { Text(f.arrow).foregroundStyle(f.color) }
                            Text("\(p.value ?? "") \(p.unit ?? "")").monospacedDigit()
                        }
                    }
                }
            }
        }
        .navigationTitle(analyte.name)
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func load() async {
        do {
            state = .loaded(try await model.api.labSeries(patient: patientId, key: analyte.key))
        } catch {
            if let m = model.handle(error) { state = .failed(m) }
        }
    }
}

/// Check what the server read from a report before it is saved: fix values, units, ranges and
/// flags, untick rows to leave them out, or discard the draft.
struct LabReviewView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let reportId: String
    let patientId: String

    @State private var report: LabReport?
    @State private var rows: [LabRow] = []
    @State private var lab = ""
    @State private var collected = ""
    @State private var busy = false
    @State private var confirmDiscard = false
    @State private var error: String?

    var body: some View {
        Form {
            if let report {
                if let warnings = report.warnings, !warnings.isEmpty {
                    Section {
                        ForEach(warnings, id: \.self) { Label($0, systemImage: "exclamationmark.triangle").foregroundStyle(.orange) }
                    }
                }
                Section("Report") {
                    TextField("Lab", text: $lab)
                    TextField("Collected (YYYY-MM-DD)", text: $collected)
                        .keyboardType(.numbersAndPunctuation)
                    if let f = report.filename { LabeledContent("File", value: f) }
                }
                Section {
                    ForEach($rows) { $row in
                        LabRowEditor(row: $row, editable: report.isDraft)
                    }
                } header: {
                    Text("Results (\(rows.filter(\.include).count) of \(rows.count))")
                } footer: {
                    if report.isDraft { Text("Untick a result to leave it out. Nothing is saved until you tap Save.") }
                }
            } else if let error {
                ErrorBanner(message: error) { Task { await load() } }
            } else {
                HStack { Spacer(); ProgressView(); Spacer() }
            }
        }
        .navigationTitle(report?.isDraft == false ? "Lab report" : "Review lab report")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if report?.isDraft == true {
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else { Button("Save") { Task { await save() } } }
                }
            }
            ToolbarItem(placement: .bottomBar) {
                if report != nil {
                    Button(report?.isDraft == true ? "Discard draft" : "Delete report", role: .destructive) { confirmDiscard = true }
                        .foregroundStyle(.red)
                }
            }
        }
        .confirmationDialog("Delete this lab report?", isPresented: $confirmDiscard, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { await discard() } }
        }
        .errorAlert(Binding(get: { report == nil ? nil : error }, set: { error = $0 }))
        .task { await load() }
    }

    private func load() async {
        do {
            let r = try await model.api.labReport(reportId)
            report = r
            rows = r.rows ?? []
            lab = r.labName ?? r.lab ?? ""
            collected = r.collected ?? ""
            error = nil
        } catch {
            self.error = model.handle(error)
        }
    }

    private func save() async {
        busy = true
        defer { busy = false }
        do {
            _ = try await model.api.updateLabReport(reportId, LabReportUpdate(
                lab: lab.isEmpty ? nil : lab, collected: collected.isEmpty ? nil : collected,
                reported: report?.reported, orderingProvider: report?.orderingProvider, rows: rows, save: true))
            model.refreshTick += 1
            dismiss()
        } catch {
            self.error = model.handle(error)
        }
    }

    private func discard() async {
        do {
            try await model.api.deleteLabReport(reportId)
            model.refreshTick += 1
            dismiss()
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct LabRowEditor: View {
    @Binding var row: LabRow
    let editable: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                if editable {
                    Toggle("", isOn: $row.include).labelsHidden()
                }
                TextField("Test", text: $row.name).font(.body.weight(.medium)).disabled(!editable)
                if row.confidence == "low" { Badge(text: "Check", tone: .warn) }
            }
            HStack {
                TextField("Value", text: $row.value)
                    .keyboardType(.decimalPad)
                    .frame(maxWidth: 90)
                    .disabled(!editable)
                TextField("Unit", text: Binding(get: { row.unit ?? "" }, set: { row.unit = $0.isEmpty ? nil : $0 }))
                    .frame(maxWidth: 90)
                    .disabled(!editable)
                TextField("Flag", text: Binding(get: { row.flag ?? "" }, set: { row.flag = $0.isEmpty ? nil : $0.uppercased() }))
                    .frame(maxWidth: 44)
                    .disabled(!editable)
                Spacer()
                Text(range).font(.caption).foregroundStyle(.secondary)
            }
            .font(.callout.monospacedDigit())
            if let pv = row.prevValue {
                Text("Previously \(pv)\(row.prevDate.map { " on \(Format.day($0))" } ?? "")").font(.caption).foregroundStyle(.secondary)
            }
        }
        .opacity(row.include ? 1 : 0.45)
    }

    private var range: String {
        if let lo = row.refLow, let hi = row.refHigh { return "\(Format.number(lo))–\(Format.number(hi))" }
        return row.refText ?? ""
    }
}
