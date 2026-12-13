import Foundation

/// A non-2xx reply from the server.
struct APIError: LocalizedError {
    let status: Int
    let message: String
    let code: String?

    var errorDescription: String? { message }
    var isLocked: Bool { status == 423 || code == "locked" }
    var isUnauthorized: Bool { status == 401 }
    var isNotFound: Bool { status == 404 }
}

/// A file to upload. Its bytes are read from `url` (streamed, never all in memory).
struct UploadPart {
    let filename: String
    let contentType: String
    let url: URL
}

/// Thin REST client for a MedVault server. All encryption and backups happen on the server; the
/// app only ever sees decrypted content over the connection (https, or http on your own network).
final class APIClient {
    let baseURL: URL
    private let token: () -> String?
    private let allowHttp: (String) -> Bool
    private let transport: Transport

    static let maxJSON: Int64 = 32 * 1024 * 1024
    static let maxImage: Int64 = 64 * 1024 * 1024
    static let maxFile: Int64 = 4 * 1024 * 1024 * 1024

    let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        return e
    }()

    init(baseURL: URL, token: @escaping () -> String?, allowHttp: @escaping (String) -> Bool, transport: Transport = .shared) {
        self.baseURL = baseURL
        self.token = token
        self.allowHttp = allowHttp
        self.transport = transport
    }

    var isHttps: Bool { baseURL.scheme?.lowercased() == "https" }

    /// Accepts "nas.local:8000", "https://vault.example.com/", "http://192.168.1.20:8000".
    static func normalize(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.lowercased().hasPrefix("http://") && !s.lowercased().hasPrefix("https://") { s = "https://" + s }
        while s.hasSuffix("/") { s.removeLast() }
        guard var c = URLComponents(string: s), let host = c.host, !host.isEmpty,
              c.user == nil, c.password == nil, c.query == nil, c.fragment == nil else { return nil }
        c.scheme = c.scheme?.lowercased()
        c.host = host.lowercased()
        return c.url
    }

    func url(_ path: String, query: [String: String?] = [:]) -> URL {
        var c = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        let basePath = c.percentEncodedPath.hasSuffix("/") ? String(c.percentEncodedPath.dropLast()) : c.percentEncodedPath
        c.percentEncodedPath = basePath + "/" + path
        let items = query.compactMap { k, v in v.map { URLQueryItem(name: k, value: $0) } }.sorted { $0.name < $1.name }
        c.queryItems = items.isEmpty ? nil : items
        return c.url!
    }

    /// One path segment, percent-encoded (ids never contain slashes, but be safe).
    static func seg(_ id: String) -> String {
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "/?#;")
        return id.addingPercentEncoding(withAllowedCharacters: allowed) ?? id
    }

    // MARK: Auth / status

    func status() async throws -> ServerStatus { try await get("api/status") }

    func login(username: String, password: String, device: String?) async throws -> LoginResponse {
        try await send("POST", "api/auth/login", body: LoginRequest(username: username, password: password, device: device),
                       authenticated: false, sensitive: false)
    }

    func ssoStartURL(provider: String, redirect: String, state: String, challenge: String) -> URL {
        url("api/auth/sso/\(Self.seg(provider))/start",
            query: ["app_redirect": redirect, "app_state": state, "code_challenge": challenge])
    }

    func ssoExchange(ticket: String, verifier: String) async throws -> LoginResponse {
        try await send("POST", "api/auth/sso/exchange", body: SsoExchangeRequest(ticket: ticket, codeVerifier: verifier),
                       authenticated: false)
    }

    func logout() async throws {
        try await sendNoContent("POST", "api/auth/logout", body: [String: String]())
    }

    /// Sends the vault passphrase or recovery key. Refused over http: these also decrypt the backups.
    func unlock(passphrase: String?, recoveryKey: String?) async throws {
        guard isHttps else {
            throw InsecureConnectionError(message: "The vault key is never sent over unencrypted http. Use an https address.")
        }
        try await sendNoContent("POST", "api/vault/unlock", body: UnlockRequest(passphrase: passphrase, recoveryKey: recoveryKey),
                                sensitive: true)
    }

    func prefs() async throws -> ServerPrefs { try await get("api/prefs") }

    // MARK: Patients

    func patients() async throws -> [Patient] { try await get("api/patients") }
    func patient(_ id: String) async throws -> Patient { try await get("api/patients/\(Self.seg(id))") }
    func createPatient(_ input: PatientInput) async throws -> Patient { try await send("POST", "api/patients", body: input) }
    func deletePatient(_ id: String) async throws { try await sendNoContent("DELETE", "api/patients/\(Self.seg(id))") }

    func importToPatient(_ id: String, parts: [UploadPart]) async throws -> ImportResult {
        try await upload("api/patients/\(Self.seg(id))/import", parts: parts, kind: nil)
    }

    // MARK: Studies

    func studies(patient: String) async throws -> [Study] { try await get("api/patients/\(Self.seg(patient))/studies") }
    func study(_ id: String) async throws -> Study { try await get("api/studies/\(Self.seg(id))") }
    func createStudy(patient: String, _ input: StudyInput) async throws -> Study {
        try await send("POST", "api/patients/\(Self.seg(patient))/studies", body: input)
    }
    func deleteStudy(_ id: String) async throws { try await sendNoContent("DELETE", "api/studies/\(Self.seg(id))") }

    // MARK: Files

    func files(study: String) async throws -> [VaultFile] { try await get("api/studies/\(Self.seg(study))/files") }

    /// The server answers an upload with a list, `{files: [...]}`, or a single file.
    func uploadFiles(study: String, parts: [UploadPart], kind: FileKind?) async throws -> [VaultFile] {
        let data = try await uploadRaw("api/studies/\(Self.seg(study))/files", parts: parts, kind: kind?.rawValue)
        if let list = try? decoder.decode([VaultFile].self, from: data) { return list }
        struct Wrapped: Decodable { let files: [VaultFile] }
        if let w = try? decoder.decode(Wrapped.self, from: data) { return w.files }
        return [try decoder.decode(VaultFile.self, from: data)]
    }

    func deleteFile(_ id: String) async throws { try await sendNoContent("DELETE", "api/files/\(Self.seg(id))") }

    func thumbnail(_ fileId: String) async throws -> Data {
        try await raw("GET", url("api/files/\(Self.seg(fileId))/thumbnail"), accept: "image/*", limit: Self.maxImage).0
    }

    func content(_ fileId: String) async throws -> Data {
        try await raw("GET", url("api/files/\(Self.seg(fileId))/content"), accept: "*/*", limit: Self.maxImage).0
    }

    /// Streams a file's decrypted content into `destination` (complete file protection).
    func download(_ fileId: String, to destination: URL) async throws {
        _ = try await raw("GET", url("api/files/\(Self.seg(fileId))/content"), accept: "*/*", limit: Self.maxFile,
                          saveTo: destination)
    }

    /// Renders a DICOM frame on the server with a true window/level (HU for CT).
    func render(_ fileId: String, center: Double? = nil, width: Double? = nil, frame: Int? = nil) async throws -> RenderedImage {
        let u = url("api/files/\(Self.seg(fileId))/render", query: [
            "wc": center.map { Format.number($0, digits: 2) },
            "ww": width.map { Format.number($0, digits: 2) },
            "frame": frame.map(String.init),
        ])
        let (data, r) = try await raw("GET", u, accept: "image/jpeg", limit: Self.maxImage)
        func d(_ name: String) -> Double? {
            guard let s = r.value(forHTTPHeaderField: name), let v = Double(s), v.isFinite else { return nil }
            return v
        }
        func i(_ name: String) -> Int? { r.value(forHTTPHeaderField: name).flatMap { Int($0) } }
        let rgb = r.value(forHTTPHeaderField: "X-Rgb")?.lowercased()
        return RenderedImage(
            data: data,
            center: d("X-Window-Center") ?? center ?? 0,
            width: d("X-Window-Width").flatMap { $0 > 0 ? $0 : nil } ?? width ?? 1,
            defaultCenter: d("X-Default-Center"),
            defaultWidth: d("X-Default-Width"),
            min: d("X-Min"),
            max: d("X-Max"),
            frames: min(max(i("X-Frames") ?? 1, 1), 100_000),
            frame: max(i("X-Frame") ?? frame ?? 0, 0),
            rgb: rgb == "1" || rgb == "true",
            modality: r.value(forHTTPHeaderField: "X-Modality"))
    }

    // MARK: Activity

    func activity(patient: String? = nil, study: String? = nil, before: Int64? = nil, limit: Int = 50) async throws -> ActivityPage {
        try await get("api/activity", query: ["patient_id": patient, "study_id": study,
                                              "before": before.map { String($0) }, "limit": String(limit)])
    }

    // MARK: LabsVault

    func labInfo() async throws -> LabInfo { try await get("api/labs/info") }
    func labAnalytes(patient: String) async throws -> [LabAnalyte] { try await get("api/patients/\(Self.seg(patient))/labs/analytes") }
    func labSeries(patient: String, key: String) async throws -> LabSeries {
        try await get("api/patients/\(Self.seg(patient))/labs/analytes/\(Self.seg(key))")
    }
    func labReports(patient: String) async throws -> [LabReport] { try await get("api/patients/\(Self.seg(patient))/labs/reports") }
    func labReport(_ id: String) async throws -> LabReport { try await get("api/labs/reports/\(Self.seg(id))") }
    func uploadLabReport(patient: String, part: UploadPart) async throws -> LabReport {
        try await upload("api/patients/\(Self.seg(patient))/labs/upload", parts: [part], kind: nil)
    }
    func createLabReport(patient: String, _ update: LabReportUpdate) async throws -> LabReport {
        try await send("POST", "api/patients/\(Self.seg(patient))/labs/reports", body: update)
    }
    func updateLabReport(_ id: String, _ update: LabReportUpdate) async throws -> LabReport {
        try await send("PUT", "api/labs/reports/\(Self.seg(id))", body: update)
    }
    func deleteLabReport(_ id: String) async throws { try await sendNoContent("DELETE", "api/labs/reports/\(Self.seg(id))") }

    // MARK: Vitals

    func vitalsInfo() async throws -> VitalsInfo { try await get("api/vitals/info") }
    func vitals(patient: String) async throws -> VitalsOverview { try await get("api/patients/\(Self.seg(patient))/vitals") }
    func addVital(patient: String, _ input: VitalInput) async throws -> VitalReading {
        try await send("POST", "api/patients/\(Self.seg(patient))/vitals", body: input)
    }
    /// Sends readings from Apple Health (at most 5,000 per call). Needs a server with wearable import.
    func syncVitals(patient: String, _ request: VitalsSyncRequest) async throws -> VitalsSyncResult {
        try await send("POST", "api/patients/\(Self.seg(patient))/vitals/sync", body: request)
    }

    func deleteVital(_ id: String) async throws { try await sendNoContent("DELETE", "api/vitals/\(Self.seg(id))") }

    // MARK: Plumbing

    private func get<T: Decodable>(_ path: String, query: [String: String?] = [:]) async throws -> T {
        let (data, _) = try await raw("GET", url(path, query: query), accept: "application/json", limit: Self.maxJSON)
        return try decoder.decode(T.self, from: data)
    }

    private func send<T: Decodable, B: Encodable>(_ method: String, _ path: String, body: B, authenticated: Bool = true,
                                                  sensitive: Bool = false) async throws -> T {
        let (data, _) = try await raw(method, url(path), accept: "application/json", limit: Self.maxJSON,
                                      body: try encoder.encode(body), authenticated: authenticated, sensitive: sensitive)
        return try decoder.decode(T.self, from: data)
    }

    private func sendNoContent<B: Encodable>(_ method: String, _ path: String, body: B, sensitive: Bool = false) async throws {
        _ = try await raw(method, url(path), accept: "application/json", limit: Self.maxJSON,
                          body: try encoder.encode(body), sensitive: sensitive)
    }

    private func sendNoContent(_ method: String, _ path: String) async throws {
        _ = try await raw(method, url(path), accept: "application/json", limit: Self.maxJSON)
    }

    private func upload<T: Decodable>(_ path: String, parts: [UploadPart], kind: String?) async throws -> T {
        try decoder.decode(T.self, from: try await uploadRaw(path, parts: parts, kind: kind))
    }

    private func uploadRaw(_ path: String, parts: [UploadPart], kind: String?) async throws -> Data {
        let boundary = "MedVault-" + UUID().uuidString
        let bodyFile = try Multipart.write(parts: parts, kind: kind, boundary: boundary)
        defer { try? FileManager.default.removeItem(at: bodyFile) }
        return try await raw("POST", url(path), accept: "application/json", limit: Self.maxJSON,
                             contentType: "multipart/form-data; boundary=\(boundary)", uploadFrom: bodyFile).0
    }

    @discardableResult
    private func raw(_ method: String, _ url: URL, accept: String, limit: Int64, body: Data? = nil,
                     contentType: String = "application/json", uploadFrom: URL? = nil, saveTo: URL? = nil,
                     authenticated: Bool = true, sensitive: Bool = false) async throws -> (Data, HTTPURLResponse) {
        try CleartextPolicy.check(url, sensitive: sensitive, allowed: allowHttp)
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue(accept, forHTTPHeaderField: "Accept")
        if body != nil || uploadFrom != nil { req.setValue(contentType, forHTTPHeaderField: "Content-Type") }
        if authenticated, let t = token() { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
        req.httpBody = body
        let (data, response) = try await transport.perform(req, limit: limit, uploadFrom: uploadFrom, saveTo: saveTo)
        guard (200..<300).contains(response.statusCode) else {
            if let saveTo { try? FileManager.default.removeItem(at: saveTo) }
            throw error(for: response, data: data)
        }
        return (data, response)
    }

    func error(for response: HTTPURLResponse, data: Data) -> APIError {
        let status = response.statusCode
        let parsed = try? JSONDecoder().decode(ErrorBody.self, from: data)
        let message = parsed?.error ?? Self.detailMessage(data) ?? HTTPURLResponse.localizedString(forStatusCode: status).capitalized
        switch (status, parsed?.code) {
        case (423, _), (_, "locked"?): return APIError(status: 423, message: message, code: "locked")
        case (_, "setup_required"?): return APIError(status: status, message: "Finish setting up MedVault in its web interface first.", code: "setup_required")
        case (_, "sso_expired"?): return APIError(status: status, message: "Single sign-on took too long. Please try again.", code: "sso_expired")
        case (_, "sso_pkce"?): return APIError(status: status, message: "Single sign-on couldn't be verified. Please try again.", code: "sso_pkce")
        case (413, _): return APIError(status: 413, message: "File is larger than the server's upload limit.", code: parsed?.code)
        default:
            if (300..<400).contains(status) {
                return APIError(status: status, message: "The server tried to redirect the app (HTTP \(status)). Check the address, including https.", code: nil)
            }
            return APIError(status: status, message: message, code: parsed?.code)
        }
    }

    /// FastAPI-style `{"detail": "..."}` or `{"detail": [{"msg": "..."}]}`.
    static func detailMessage(_ data: Data) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        if let s = obj["detail"] as? String { return s }
        if let list = obj["detail"] as? [[String: Any]] {
            let msgs = list.compactMap { $0["msg"] as? String }
            return msgs.isEmpty ? nil : msgs.joined(separator: "; ")
        }
        return nil
    }
}

/// Writes a multipart/form-data body to a protected temporary file, streaming each part's bytes.
enum Multipart {
    static func write(parts: [UploadPart], kind: String?, boundary: String) throws -> URL {
        let out = SecureFiles.tempURL(ext: "multipart")
        FileManager.default.createFile(atPath: out.path, contents: nil, attributes: [.protectionKey: FileProtectionType.complete])
        let h = try FileHandle(forWritingTo: out)
        defer { try? h.close() }
        func w(_ s: String) throws { try h.write(contentsOf: Data(s.utf8)) }
        if let kind {
            try w("--\(boundary)\r\nContent-Disposition: form-data; name=\"kind\"\r\n\r\n\(kind)\r\n")
        }
        for part in parts {
            let name = part.filename.replacingOccurrences(of: "\"", with: "'").replacingOccurrences(of: "\r", with: "")
                .replacingOccurrences(of: "\n", with: "")
            try w("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(name)\"\r\nContent-Type: \(part.contentType)\r\n\r\n")
            let scoped = part.url.startAccessingSecurityScopedResource()
            defer { if scoped { part.url.stopAccessingSecurityScopedResource() } }
            let input = try FileHandle(forReadingFrom: part.url)
            defer { try? input.close() }
            while let chunk = try input.read(upToCount: 256 * 1024), !chunk.isEmpty {
                try h.write(contentsOf: chunk)
            }
            try w("\r\n")
        }
        try w("--\(boundary)--\r\n")
        return out
    }
}
