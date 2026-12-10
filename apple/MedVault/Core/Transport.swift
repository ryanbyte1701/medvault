import Foundation
import Security

struct ResponseTooLargeError: LocalizedError {
    var errorDescription: String? { "The server sent an unexpectedly large reply." }
}

/// The one URLSession the app uses, for API calls and images alike.
///
/// - No cookies, no URL cache, no credential storage: nothing from the server is written to disk
///   by the networking stack.
/// - Redirects are never followed, so an https request can't be bounced to http and a 307/308
///   can't re-post a password or the vault key elsewhere.
/// - The system trust store is used, plus a leaf certificate the user approved for this exact
///   host and port after seeing its SHA-256 fingerprint (trust on first use).
/// - Replies are size-limited while they stream in.
final class Transport: NSObject, URLSessionDataDelegate {
    static let shared = Transport()

    /// Approved certificate pins; read on every TLS handshake.
    var pins: () -> Set<String> = { [] }

    private var session: URLSession!
    private let lock = NSLock()
    private var tasks: [Int: TaskState] = [:]

    private final class TaskState {
        let limit: Int64
        var data = Data()
        var file: FileHandle?
        var received: Int64 = 0
        var response: HTTPURLResponse?
        var failure: Error?
        let continuation: CheckedContinuation<(Data, HTTPURLResponse), Error>

        init(limit: Int64, file: FileHandle?, continuation: CheckedContinuation<(Data, HTTPURLResponse), Error>) {
            self.limit = limit
            self.file = file
            self.continuation = continuation
        }
    }

    static let userAgent: String = {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "1.0"
        let os = ProcessInfo.processInfo.operatingSystemVersion
        #if targetEnvironment(macCatalyst)
        let platform = "macOS"
        #else
        let platform = ProcessInfo.processInfo.isiOSAppOnMac ? "macOS" : "iOS"
        #endif
        return "MedVault-iOS/\(version) (\(platform) \(os.majorVersion).\(os.minorVersion))"
    }()

    override init() {
        super.init()
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.httpCookieAcceptPolicy = .never
        config.urlCredentialStorage = nil
        config.timeoutIntervalForRequest = 300
        config.timeoutIntervalForResource = 60 * 60
        config.waitsForConnectivity = false
        config.httpAdditionalHeaders = ["User-Agent": Transport.userAgent]
        config.tlsMinimumSupportedProtocolVersion = .TLSv12
        session = URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }

    /// Runs a request and returns the body. With `saveTo`, the body streams into that file
    /// (created with complete file protection) and the returned data is empty.
    func perform(_ request: URLRequest, limit: Int64, uploadFrom: URL? = nil, saveTo: URL? = nil) async throws -> (Data, HTTPURLResponse) {
        var handle: FileHandle?
        if let saveTo {
            FileManager.default.createFile(atPath: saveTo.path, contents: nil,
                                           attributes: [.protectionKey: FileProtectionType.complete])
            handle = try FileHandle(forWritingTo: saveTo)
        }
        let task: URLSessionTask = if let uploadFrom {
            session.uploadTask(with: request, fromFile: uploadFrom)
        } else {
            session.dataTask(with: request)
        }
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                lock.lock()
                tasks[task.taskIdentifier] = TaskState(limit: limit, file: handle, continuation: continuation)
                lock.unlock()
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }

    private func state(_ task: URLSessionTask) -> TaskState? {
        lock.lock(); defer { lock.unlock() }
        return tasks[task.taskIdentifier]
    }

    // MARK: URLSessionDataDelegate

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        guard let s = state(dataTask) else { return completionHandler(.cancel) }
        s.response = response as? HTTPURLResponse
        if response.expectedContentLength > s.limit {
            s.failure = ResponseTooLargeError()
            return completionHandler(.cancel)
        }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard let s = state(dataTask) else { return }
        s.received += Int64(data.count)
        if s.received > s.limit {
            s.failure = ResponseTooLargeError()
            dataTask.cancel()
            return
        }
        // Error bodies always go to memory so they can be read.
        if let file = s.file, let r = s.response, (200..<300).contains(r.statusCode) {
            do { try file.write(contentsOf: data) } catch { s.failure = error; dataTask.cancel() }
        } else {
            s.data.append(data)
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let s = tasks.removeValue(forKey: task.taskIdentifier)
        lock.unlock()
        guard let s else { return }
        try? s.file?.close()
        if let failure = s.failure {
            s.continuation.resume(throwing: failure)
        } else if let error {
            s.continuation.resume(throwing: error)
        } else if let response = s.response ?? task.response as? HTTPURLResponse {
            s.continuation.resume(returning: (s.data, response))
        } else {
            s.continuation.resume(throwing: URLError(.badServerResponse))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = space.serverTrust else {
            // No client certificates or HTTP auth prompts.
            return completionHandler(.cancelAuthenticationChallenge, nil)
        }
        if SecTrustEvaluateWithError(trust, nil) {
            return completionHandler(.useCredential, URLCredential(trust: trust))
        }
        guard let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate], let leaf = chain.first else {
            return completionHandler(.cancelAuthenticationChallenge, nil)
        }
        let fingerprint = CertPins.fingerprint(leaf)
        let port = space.port > 0 ? space.port : 443
        if pins().contains(CertPins.key(host: space.host, port: port, fingerprint: fingerprint)) {
            return completionHandler(.useCredential, URLCredential(trust: trust))
        }
        let subject = (SecCertificateCopySubjectSummary(leaf) as String?) ?? space.host
        state(task)?.failure = UntrustedCertificateError(fingerprint: fingerprint, subject: subject, host: space.host.lowercased(), port: port)
        completionHandler(.cancelAuthenticationChallenge, nil)
    }
}
