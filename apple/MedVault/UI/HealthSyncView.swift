import SwiftUI

/// Link Apple Health to one patient's Vitals, sync now, or stop.
struct HealthSyncView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let patient: Patient

    @State private var sync = HealthSync.shared
    @State private var busy = false
    @State private var message: String?
    @State private var error: String?

    private var linkedHere: Bool { sync.settings?.patientId == patient.id }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Label {
                        Text("Blood pressure, blood oxygen (SpO2), body temperature and resting heart rate from Apple Health go to \(patient.name)'s Vitals: from Apple Watch, Oura, Withings, OMRON, Qardio, Ultrahuman, RingConn and any other app that writes them to Health.")
                    } icon: {
                        Image(systemName: "heart.text.square.fill").foregroundStyle(.pink)
                    }
                    .font(.callout)
                }

                if !sync.available {
                    Section { Text("Apple Health isn't available on this device.").foregroundStyle(.secondary) }
                } else if linkedHere, let s = sync.settings {
                    Section("Status") {
                        LabeledContent("Syncing to", value: s.patientName)
                        if let last = s.lastSync {
                            LabeledContent("Last sync", value: last.formatted(.relative(presentation: .named)))
                        }
                        if let r = s.lastResult { Text(r).foregroundStyle(.secondary) }
                        if let e = s.lastError { Text(e).foregroundStyle(.orange) }
                    }
                    Section {
                        Toggle("Sync when I open MedVault", isOn: Binding(get: { s.auto }, set: { sync.setAuto($0) }))
                        Button {
                            Task { await run(fullHistory: false) }
                        } label: {
                            HStack { Text("Sync now"); Spacer(); if busy || sync.running { ProgressView() } }
                        }
                        .disabled(busy || sync.running)
                        Button("Read the last year again") { Task { await run(fullHistory: true) } }
                            .disabled(busy || sync.running)
                    } footer: {
                        Text("iOS lets apps read Apple Health only while the device is unlocked, so MedVault syncs when you open it (at most hourly) or when you tap Sync now. Readings already on the server are never added twice.")
                    }
                    Section {
                        Button("Stop syncing", role: .destructive) { sync.unlink() }
                    } footer: {
                        Text("Readings already sent stay in \(patient.name)'s Vitals. To change what MedVault may read, open the Health app › your profile › Apps › MedVault.")
                    }
                } else {
                    if let other = sync.settings {
                        Section {
                            Text("Apple Health on this device currently syncs to \(other.patientName). Switching sends it to \(patient.name) instead.")
                                .foregroundStyle(.secondary)
                        }
                    }
                    Section {
                        Button {
                            Task { await start() }
                        } label: {
                            HStack {
                                Text("Sync Apple Health to \(patient.name)").bold()
                                Spacer()
                                if busy { ProgressView() }
                            }
                        }
                        .disabled(busy)
                    } footer: {
                        Text("iOS asks which data MedVault may read. MedVault only reads; it never writes to Apple Health, and nothing is stored on this device. The first sync reads the last year.")
                    }
                }

                if let message {
                    Section { Label(message, systemImage: "checkmark.circle").foregroundStyle(.green) }
                }
                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationTitle("Apple Health")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
        }
    }

    private func start() async {
        busy = true
        defer { busy = false }
        error = nil
        do {
            try await sync.requestAccess()
        } catch {
            self.error = "Apple Health access couldn't be requested: \(error.localizedDescription)"
            return
        }
        sync.link(patientId: patient.id, patientName: patient.name)
        await run(fullHistory: true)
    }

    private func run(fullHistory: Bool) async {
        busy = true
        defer { busy = false }
        error = nil
        message = nil
        switch await sync.syncNow(api: model.api, fullHistory: fullHistory) {
        case .success(let text):
            message = text
            model.refreshTick += 1
        case .failure(let e):
            if let api = e as? APIError, api.isNotFound || api.status == 405 {
                error = "Your MedVault server doesn't accept synced vitals yet. Update it to the latest version."
            } else {
                error = model.handle(e)
            }
        }
    }
}
