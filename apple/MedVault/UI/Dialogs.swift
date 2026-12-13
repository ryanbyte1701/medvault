import SwiftUI

/// The server restarted and its vault is locked: unlock it with the passphrase or recovery key.
/// Neither is ever stored on the device.
struct UnlockVaultView: View {
    @Environment(AppModel.self) private var model
    @State private var useRecoveryKey = false
    @State private var secret = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("The MedVault server was restarted, so its vault is locked. Unlock it to keep going.")
                        .foregroundStyle(.secondary)
                }
                Section {
                    Picker("Unlock with", selection: $useRecoveryKey) {
                        Text("Passphrase").tag(false)
                        Text("Recovery key").tag(true)
                    }
                    .pickerStyle(.segmented)
                    SecureField(useRecoveryKey ? "Recovery key" : "Vault passphrase", text: $secret)
                        .textContentType(.password)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onSubmit { Task { await unlock() } }
                } footer: {
                    if !model.api.isHttps {
                        Text("This server uses http, so the vault key can't be sent from the app. Unlock it in the web app over https.")
                    }
                }
                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationTitle("Unlock vault")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Sign out", role: .destructive) { model.signOut() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else {
                        Button("Unlock") { Task { await unlock() } }.disabled(secret.isEmpty)
                    }
                }
            }
        }
    }

    private func unlock() async {
        busy = true
        defer { busy = false }
        error = nil
        do {
            let value = secret.trimmingCharacters(in: .whitespacesAndNewlines)
            try await model.api.unlock(passphrase: useRecoveryKey ? nil : value, recoveryKey: useRecoveryKey ? value : nil)
            secret = ""
            model.vaultLocked = false
            model.refreshTick += 1
        } catch {
            if let api = error as? APIError, api.isLocked || api.status == 400 || api.status == 403 {
                self.error = api.message
            } else {
                self.error = model.handle(error)
            }
        }
    }
}

/// Trust on first use for a self-signed or private-CA certificate.
struct CertificatePrompt: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let cert: UntrustedCertificateError

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Label("This device doesn't trust the certificate of \(cert.host).", systemImage: "exclamationmark.shield")
                        .foregroundStyle(.orange)
                    Text("That's expected for a server with a self-signed certificate. Compare the fingerprint below with your server's certificate (for example `openssl x509 -noout -fingerprint -sha256 -in cert.pem` on the server). Approve it only if they match.")
                        .font(.callout)
                }
                Section("Certificate") {
                    LabeledContent("Server", value: cert.port == 443 ? cert.host : "\(cert.host):\(cert.port)")
                    LabeledContent("Subject", value: cert.subject)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("SHA-256 fingerprint").font(.caption).foregroundStyle(.secondary)
                        Text(cert.fingerprint)
                            .font(.system(.footnote, design: .monospaced))
                            .textSelection(.enabled)
                    }
                }
                Section {
                    Button("Trust this certificate for \(cert.host)") {
                        model.approve(cert)
                        dismiss()
                    }
                    Button("Cancel", role: .cancel) {
                        model.certificatePrompt = nil
                        dismiss()
                    }
                } footer: {
                    Text("It is trusted for this server address only. You can forget approved certificates in Settings.")
                }
            }
            .navigationTitle("Check the certificate")
            .navigationBarTitleDisplayMode(.inline)
        }
    }
}
