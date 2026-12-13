import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var status: ServerStatus?
    @State private var confirmSignOut = false
    @State private var forgotCerts = false

    private static let lockChoices = [0, 60, 300, 900]

    private static func lockLabel(_ seconds: Int) -> String {
        seconds == 0 ? "Immediately" : seconds == 60 ? "After 1 minute" : "After \(seconds / 60) minutes"
    }

    var body: some View {
        @Bindable var model = model
        NavigationStack {
            Form {
                Section("Server") {
                    LabeledContent("Address", value: model.server?.absoluteString ?? "")
                    if let u = model.username { LabeledContent("Signed in as", value: u) }
                    if let v = status?.version { LabeledContent("MedVault version", value: v) }
                    if let s = status {
                        LabeledContent("Vault", value: s.isUnlocked ? "Unlocked" : "Locked")
                    }
                    if model.server?.scheme == "http" {
                        Label("This connection isn't encrypted. Use it only on your own network.", systemImage: "exclamationmark.triangle")
                            .foregroundStyle(.orange)
                    }
                }

                Section {
                    Picker("Lock the app", selection: $model.lockAfter) {
                        ForEach(Self.lockChoices, id: \.self) { Text(Self.lockLabel($0)).tag($0) }
                    }
                } header: {
                    Text("Privacy")
                } footer: {
                    if model.deviceHasPasscode {
                        Text("MedVault locks after it's been in the background this long, and opens again with Face ID, Touch ID or your passcode. The app is hidden in the app switcher and while the screen is recorded or mirrored.")
                    } else {
                        Text("This device has no passcode, so MedVault can't lock itself. Set a passcode in the Settings app.")
                            .foregroundStyle(.orange)
                    }
                }

                Section("Appearance") {
                    Picker("Theme", selection: $model.theme) {
                        ForEach(ThemeChoice.allCases) { Text($0.label).tag($0) }
                    }
                }

                Section {
                    Button("Forget approved certificates") {
                        model.forgetCertificates()
                        forgotCerts = true
                    }
                    .disabled(model.pins.isEmpty)
                } footer: {
                    Text(forgotCerts ? "Done. You'll be asked again the next time a server uses a self-signed certificate."
                         : "\(model.pins.count) self-signed certificate\(model.pins.count == 1 ? "" : "s") approved.")
                }

                Section {
                    Button("Sign out", role: .destructive) { confirmSignOut = true }
                } footer: {
                    Text("Your records stay on the server. Signing out removes the session and anything cached on this device.")
                }

                Section("About") {
                    LabeledContent("App version", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
                    Text("Encryption and backups happen on your MedVault server. This device never stores the vault passphrase or recovery key.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
            .confirmationDialog("Sign out of MedVault?", isPresented: $confirmSignOut, titleVisibility: .visible) {
                Button("Sign out", role: .destructive) {
                    model.signOut()
                    dismiss()
                }
            }
            .task { status = try? await model.api.status() }
        }
    }
}
