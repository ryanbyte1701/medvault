import Charts
import SwiftUI

/// Vitals: blood pressure, pulse, SpO2 and temperature readings over time.
struct VitalsTab: View {
    @Environment(AppModel.self) private var model
    let patient: Patient

    @State private var state: Loadable<VitalsOverview> = .loading
    @State private var info: VitalsInfo?
    @State private var unavailable = false
    @State private var adding = false
    @State private var showHealth = false
    @State private var measure: Measure = .bp
    @State private var confirmDelete: VitalReading?
    @State private var error: String?

    enum Measure: String, CaseIterable, Identifiable {
        case bp = "Blood pressure", pulse = "Pulse", spo2 = "SpO2", temp = "Temperature"
        var id: String { rawValue }
    }

    var body: some View {
        List {
            switch state {
            case .loading:
                HStack { Spacer(); ProgressView(); Spacer() }.listRowBackground(Color.clear)
            case .failed(let m):
                ErrorBanner(message: m) { Task { await load() } }.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            case .loaded(let o):
                if unavailable {
                    ContentUnavailableView("Vitals aren't available", systemImage: "heart.text.square",
                                           description: Text("This server doesn't have Vitals yet. Update MedVault on the server."))
                        .listRowBackground(Color.clear)
                } else if (o.readings ?? []).isEmpty {
                    ContentUnavailableView {
                        Label("No readings yet", systemImage: "heart.text.square")
                    } description: {
                        Text("Add blood pressure, pulse, SpO2 or temperature from a home cuff, pulse oximeter or thermometer.")
                    } actions: {
                        Button("Add reading") { adding = true }.buttonStyle(.borderedProminent)
                        Button("Sync Apple Health") { showHealth = true }
                    }
                    .listRowBackground(Color.clear)
                } else {
                    content(o)
                }
            }
        }
        .refreshable { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button { adding = true } label: { Label("Add reading", systemImage: "plus") }
                    Button { showHealth = true } label: { Label("Apple Health…", systemImage: "heart.text.square") }
                } label: {
                    Label("Add", systemImage: "plus")
                }
                .disabled(unavailable)
            }
        }
        .sheet(isPresented: $showHealth) {
            HealthSyncView(patient: patient)
        }
        .sheet(isPresented: $adding) {
            AddVitalView(patientId: patient.id, info: info) { Task { await load() } }
        }
        .confirmationDialog("Delete this reading?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let r = confirmDelete { Task { await delete(r) } } }
        }
        .errorAlert($error)
        .task(id: model.refreshTick) { await load() }
    }

    @ViewBuilder
    private func content(_ o: VitalsOverview) -> some View {
        let readings = o.readings ?? []
        if let alerts = o.alerts, !alerts.isEmpty {
            Section {
                Label("Latest out of range: \(alerts.joined(separator: ", "))", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.red)
            }
        }
        Section("Latest") {
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 12) {
                if let r = o.latest?.bp, let s = r.systolic, let d = r.diastolic {
                    VitalCard(title: "Blood pressure", value: "\(s)/\(d)", unit: "mmHg", when: r.takenAt,
                              level: level(info?.bpCategories, r.bpCategory))
                }
                if let r = o.latest?.pulse, let p = r.pulse {
                    VitalCard(title: "Pulse", value: "\(p)", unit: "bpm", when: r.takenAt, level: level(info?.pulseLevels, r.pulseLevel))
                }
                if let r = o.latest?.spo2, let s = r.spo2 {
                    VitalCard(title: "SpO2", value: "\(s)", unit: "%", when: r.takenAt, level: level(info?.spo2Levels, r.spo2Level))
                }
                if let r = o.latest?.temp, let t = r.tempDisplay {
                    VitalCard(title: "Temperature", value: t, unit: "", when: r.takenAt, level: level(info?.tempLevels, r.tempLevel))
                }
            }
            .listRowInsets(EdgeInsets(top: 8, leading: 8, bottom: 8, trailing: 8))
            .listRowBackground(Color.clear)
        }
        Section {
            Picker("Measure", selection: $measure) {
                ForEach(Measure.allCases) { Text($0 == .temp ? "Temp" : $0 == .bp ? "BP" : $0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            VitalsChart(readings: readings, measure: measure)
                .frame(height: 200)
        } header: {
            Text("Trend")
        } footer: {
            if let avg = o.avg30, (avg.count ?? 0) > 0 {
                Text(averages(avg))
            }
        }
        Section("Readings") {
            ForEach(readings) { r in
                ReadingRow(reading: r, info: info)
                    .swipeActions {
                        Button(role: .destructive) { confirmDelete = r } label: { Label("Delete", systemImage: "trash") }
                    }
            }
        }
    }

    private func level(_ map: [String: VitalLevel]?, _ key: String?) -> VitalLevel? {
        map?.snake(key)
    }

    private func averages(_ a: VitalsAverages) -> String {
        var parts: [String] = []
        if let s = a.systolic, let d = a.diastolic { parts.append("BP \(Format.number(s, digits: 0))/\(Format.number(d, digits: 0))") }
        if let p = a.pulse { parts.append("pulse \(Format.number(p, digits: 0))") }
        if let s = a.spo2 { parts.append("SpO2 \(Format.number(s, digits: 0))%") }
        if let t = a.tempC { parts.append("temp \(Format.number(t, digits: 1)) °C") }
        return "30-day average: " + parts.joined(separator: " · ")
    }

    private func load() async {
        do {
            if info == nil { info = try? await model.api.vitalsInfo() }
            let o = try await model.api.vitals(patient: patient.id)
            unavailable = false
            state = .loaded(o)
        } catch let e as APIError where e.isNotFound {
            unavailable = true
            state = .loaded(VitalsOverview())
        } catch {
            if let m = model.handle(error) { state = .failed(m) }
        }
    }

    private func delete(_ r: VitalReading) async {
        do {
            try await model.api.deleteVital(r.id)
            await load()
        } catch {
            self.error = model.handle(error)
        }
    }
}

struct VitalCard: View {
    let title: String
    let value: String
    let unit: String
    let when: String?
    let level: VitalLevel?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.title2.bold().monospacedDigit())
                Text(unit).font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                if let level { Badge(text: level.label, tone: Badge.Tone(level.tone)) }
                Spacer()
                Text(Format.relative(when)).font(.caption2).foregroundStyle(.secondary)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14))
    }
}

struct VitalsChart: View {
    let readings: [VitalReading]
    let measure: VitalsTab.Measure

    private struct P: Identifiable {
        let id: String
        let date: Date
        let value: Double
        let series: String
    }

    private var points: [P] {
        readings.flatMap { r -> [P] in
            guard let d = Format.date(r.takenAt) else { return [] }
            switch measure {
            case .bp:
                guard let s = r.systolic, let di = r.diastolic else { return [] }
                return [P(id: r.id + "s", date: d, value: Double(s), series: "Systolic"),
                        P(id: r.id + "d", date: d, value: Double(di), series: "Diastolic")]
            case .pulse:
                return r.pulse.map { [P(id: r.id, date: d, value: Double($0), series: "Pulse")] } ?? []
            case .spo2:
                return r.spo2.map { [P(id: r.id, date: d, value: Double($0), series: "SpO2")] } ?? []
            case .temp:
                return r.tempC.map { [P(id: r.id, date: d, value: $0, series: "Temperature")] } ?? []
            }
        }
        .sorted { $0.date < $1.date }
    }

    private struct Guide: Identifiable {
        let name: String
        let value: Double
        let color: Color
        var id: String { name }
    }

    /// Dashed lines at the edges of the normal range.
    private var guides: [Guide] {
        switch measure {
        case .bp: return [Guide(name: "Systolic 120", value: 120, color: .green), Guide(name: "Diastolic 80", value: 80, color: .green)]
        case .pulse: return [Guide(name: "High", value: 100, color: .orange)]
        case .spo2: return [Guide(name: "Normal", value: 95, color: .green)]
        case .temp: return [Guide(name: "Fever", value: 38, color: .red)]
        }
    }

    var body: some View {
        let pts = points
        if pts.isEmpty {
            Text("No \(measure.rawValue.lowercased()) readings yet.")
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            Chart {
                ForEach(guides) { g in
                    RuleMark(y: .value(g.name, g.value))
                        .foregroundStyle(g.color.opacity(0.45))
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [4]))
                }
                ForEach(pts) { p in
                    LineMark(x: .value("When", p.date), y: .value("Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                    PointMark(x: .value("When", p.date), y: .value("Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                        .symbolSize(24)
                }
            }
            .chartYScale(domain: .automatic(includesZero: false))
            .chartLegend(measure == .bp ? .visible : .hidden)
        }
    }
}

struct ReadingRow: View {
    let reading: VitalReading
    let info: VitalsInfo?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(reading.isDaily ? "\(Format.day(reading.takenAt)) · daily average" : Format.dateTime(reading.takenAt))
                    .font(.subheadline.weight(.medium))
                Spacer()
                if let origin { Text(origin).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
            }
            HStack(spacing: 10) {
                if let s = reading.systolic, let d = reading.diastolic { metric("\(s)/\(d)", "mmHg", info?.bpCategories?.snake(reading.bpCategory)) }
                if let p = reading.pulse { metric("\(p)", "bpm", info?.pulseLevels?.snake(reading.pulseLevel)) }
                if let s = reading.spo2 {
                    metric("\(s)%", reading.spo2Min.map { "SpO2, low \($0)%" } ?? "SpO2", info?.spo2Levels?.snake(reading.spo2Level))
                }
                if let t = reading.tempDisplay { metric(t, "", info?.tempLevels?.snake(reading.tempLevel)) }
            }
            if let n = reading.notes, !n.isEmpty { Text(n).font(.caption).foregroundStyle(.secondary) }
        }
    }

    /// Where a synced or imported reading came from, such as "Oura" or "Apple Health".
    private var origin: String? {
        switch reading.source {
        case nil, "manual"?: return nil
        case "healthkit"?: return reading.app ?? "Apple Health"
        case "health_connect"?: return reading.app ?? "Health Connect"
        default: return reading.app ?? "Imported"
        }
    }

    private func metric(_ value: String, _ unit: String, _ level: VitalLevel?) -> some View {
        HStack(spacing: 3) {
            Text(value).font(.callout.monospacedDigit().weight(.semibold))
                .foregroundStyle(level.map { Badge.Tone($0.tone) == .neutral || Badge.Tone($0.tone) == .ok ? Color.primary : Badge.Tone($0.tone).color } ?? .primary)
            if !unit.isEmpty { Text(unit).font(.caption2).foregroundStyle(.secondary) }
        }
    }
}

struct AddVitalView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let patientId: String
    let info: VitalsInfo?
    let onSaved: () -> Void

    @State private var when = Date()
    @State private var systolic = ""
    @State private var diastolic = ""
    @State private var pulse = ""
    @State private var spo2 = ""
    @State private var temp = ""
    @AppStorage("tempUnit") private var tempUnit = Locale.current.measurementSystem == .us ? "F" : "C"
    @State private var arm = ""
    @State private var position = ""
    @State private var notes = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    DatePicker("When", selection: $when, in: ...Date())
                }
                Section("Blood pressure") {
                    HStack {
                        TextField("Systolic", text: $systolic).keyboardType(.numberPad)
                        Text("/").foregroundStyle(.secondary)
                        TextField("Diastolic", text: $diastolic).keyboardType(.numberPad)
                        Text("mmHg").foregroundStyle(.secondary)
                    }
                    if !systolic.isEmpty, let arms = info?.arms, !arms.isEmpty {
                        Picker("Arm", selection: $arm) {
                            Text("Not set").tag("")
                            ForEach(arms.sorted(by: { $0.key < $1.key }), id: \.key) { Text($0.value).tag($0.key) }
                        }
                    }
                    if !systolic.isEmpty, let positions = info?.positions, !positions.isEmpty {
                        Picker("Position", selection: $position) {
                            Text("Not set").tag("")
                            ForEach(positions.sorted(by: { $0.key < $1.key }), id: \.key) { Text($0.value).tag($0.key) }
                        }
                    }
                }
                Section {
                    HStack { TextField("Pulse", text: $pulse).keyboardType(.numberPad); Text("bpm").foregroundStyle(.secondary) }
                    HStack { TextField("SpO2", text: $spo2).keyboardType(.numberPad); Text("%").foregroundStyle(.secondary) }
                    HStack {
                        TextField("Temperature", text: $temp).keyboardType(.decimalPad)
                        Picker("Unit", selection: $tempUnit) {
                            Text("°C").tag("C")
                            Text("°F").tag("F")
                        }
                        .pickerStyle(.segmented)
                        .frame(width: 110)
                    }
                }
                Section {
                    TextField("Notes", text: $notes, axis: .vertical).lineLimit(1...4)
                }
                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationTitle("New reading")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else { Button("Save") { Task { await save() } } }
                }
            }
        }
    }

    private func int(_ s: String) -> Int? { Int(s.trimmingCharacters(in: .whitespaces)) }

    private func save() async {
        busy = true
        defer { busy = false }
        error = nil
        let t = Double(temp.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces))
        let input = VitalInput(
            takenAt: Format.localMinuteString(when),
            systolic: int(systolic), diastolic: int(diastolic), pulse: int(pulse), spo2: int(spo2),
            temp: t, tempUnit: t == nil ? nil : tempUnit,
            arm: arm.isEmpty || systolic.isEmpty ? nil : arm,
            position: position.isEmpty || systolic.isEmpty ? nil : position,
            notes: notes.isEmpty ? nil : notes)
        do {
            _ = try await model.api.addVital(patient: patientId, input)
            onSaved()
            dismiss()
        } catch {
            self.error = model.handle(error)
        }
    }
}
