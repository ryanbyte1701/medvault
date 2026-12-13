import AuthenticationServices
import SwiftUI

struct LoginView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.webAuthenticationSession) private var webAuth

    @AppStorage("lastServer") private var address = ""
    @State private var username = ""
    @State private var password = ""
    @State private var allowHttp = false
    @State private var status: ServerStatus?
    @State private var checkedURL: URL?
    @State private var busy = false
    @State private var error: String?

    private var url: URL? { APIClient.normalize(address) }
    private var isHttp: Bool { url?.scheme == "http" }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    VStack(spacing: 8) {
                        Image("Logo")
                            .resizable()
                            .frame(width: 72, height: 72)
                            .clipShape(RoundedRectangle(cornerRadius: 16))
                        Text("MedVault").font(.largeTitle.bold())
                        Text("Your self-hosted, encrypted vault for imaging, labs and vitals.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .listRowBackground(Color.clear)
                }

                if let message = model.signInMessage {
                    Section { Text(message).foregroundStyle(.secondary) }
                }

                Section {
                    TextField("vault.example.com", text: $address)
                        .textContentType(.URL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onSubmit { Task { await check() } }
                    if isHttp {
                        Toggle("Allow unencrypted http on my local network", isOn: $allowHttp)
                    }
                } header: {
                    Text("Server")
                } footer: {
                    if isHttp {
                        Text("Only for a server at a private address (home network or VPN). The vault passphrase is never sent over http.")
                    } else {
                        Text("The address of your MedVault server, for example https://nas.local:8443.")
                    }
                }

                if let status, checkedURL == url {
                    if !status.isSetUp {
                        Section { Text("Finish setting up MedVault in its web interface first.") }
                    } else {
                        if status.allowsPassword {
                            Section("Sign in") {
                                TextField("Username", text: $username)
                                    .textContentType(.username)
                                    .textInputAutocapitalization(.never)
                                    .autocorrectionDisabled()
                                SecureField("Password", text: $password)
                                    .textContentType(.password)
                                    .onSubmit { Task { await signIn() } }
                                Button {
                                    Task { await signIn() }
                                } label: {
                                    HStack {
                                        Text("Sign in").bold()
                                        Spacer()
                                        if busy { ProgressView() }
                                    }
                                }
                                .disabled(busy || username.isEmpty || password.isEmpty)
                            }
                        }
                        if !status.providers.isEmpty {
                            Section {
                                ForEach(status.providers) { p in
                                    Button {
                                        Task { await signInWithSso(p) }
                                    } label: {
                                        Label("Continue with \(p.name)", systemImage: "person.badge.key")
                                    }
                                    .disabled(busy)
                                }
                            } footer: {
                                Text("Single sign-on opens a secure browser sheet. The server must use a certificate this device trusts.")
                            }
                        }
                    }
                } else {
                    Section {
                        Button {
                            Task { await check() }
                        } label: {
                            HStack {
                                Text("Continue").bold()
                                Spacer()
                                if busy { ProgressView() }
                            }
                        }
                        .disabled(busy || url == nil)
                    }
                }

                if let error {
                    Section { ErrorBanner(message: error).listRowInsets(EdgeInsets()).listRowBackground(Color.clear) }
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                if let host = url?.host { allowHttp = model.httpHosts.contains(host) }
            }
            .onChange(of: allowHttp) { _, allow in
                if let host = url?.host { model.allowHttp(host, allow) }
            }
            .onChange(of: model.refreshTick) { _, _ in Task { await check() } }
        }
    }

    private func check() async {
        guard let url else { error = "Enter your server's address."; return }
        busy = true
        defer { busy = false }
        error = nil
        if let host = url.host { model.allowHttp(host, isHttp && allowHttp) }
        do {
            status = try await model.client(for: url).status()
            checkedURL = url
            address = url.absoluteString
        } catch {
            status = nil
            self.error = model.handle(error)
        }
    }

    private func signIn() async {
        guard let url else { return }
        busy = true
        defer { busy = false }
        error = nil
        do {
            let user = username.trimmingCharacters(in: .whitespaces)
            let response = try await model.client(for: url)
                .login(username: user, password: password, device: model.deviceToken(server: url, username: user))
            password = ""
            model.signedIn(server: url, username: user, response: response)
        } catch {
            self.error = model.handle(error)
        }
    }

    private func signInWithSso(_ provider: SsoProvider) async {
        guard let url else { return }
        busy = true
        defer { busy = false }
        error = nil
        let state = Pkce.randomToken()
        let verifier = Pkce.randomToken()
        let api = model.client(for: url)
        let start = api.ssoStartURL(provider: provider.id, redirect: SsoResult.redirect, state: state,
                                    challenge: Pkce.challenge(verifier))
        do {
            let callback = try await webAuth.authenticate(using: start, callbackURLScheme: SsoResult.scheme)
            switch SsoResult.parse(callback) ?? .failed(state: nil) {
            case .ticket(let ticket, let s) where s == state:
                let response = try await api.ssoExchange(ticket: ticket, verifier: verifier)
                // The server doesn't say which username SSO signed in; ask it.
                model.signedIn(server: url, username: nil, response: response)
                if let me = try? await model.api.status().username {
                    model.setUsername(me)
                }
            case .cancelled:
                break
            default:
                error = "Single sign-on didn't finish. Please try again."
            }
        } catch let e as ASWebAuthenticationSessionError where e.code == .canceledLogin {
            // The person closed the sheet.
        } catch {
            self.error = model.handle(error)
        }
    }
}
