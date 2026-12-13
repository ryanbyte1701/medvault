import XCTest
@testable import MedVault

final class PkceTests: XCTestCase {
    func testChallengeMatchesRfc7636Example() {
        XCTAssertEqual(Pkce.challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
                       "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
    }

    func testRandomTokenIsUrlSafeAndUnique() {
        let a = Pkce.randomToken(), b = Pkce.randomToken()
        XCTAssertEqual(a.count, 43)
        XCTAssertNotEqual(a, b)
        XCTAssertNil(a.rangeOfCharacter(from: CharacterSet(charactersIn: "+/=")))
    }
}

final class SsoResultTests: XCTestCase {
    func testTicket() {
        XCTAssertEqual(SsoResult.parse(URL(string: "medvault://sso?ticket=abc&state=s1")!), .ticket("abc", state: "s1"))
    }

    func testCancelled() {
        XCTAssertEqual(SsoResult.parse(URL(string: "medvault://sso?error=cancelled&state=s1")!), .cancelled(state: "s1"))
    }

    func testAnyOtherErrorIsAPlainFailure() {
        XCTAssertEqual(SsoResult.parse(URL(string: "medvault://sso?error=Your%20account%20was%20hacked")!), .failed(state: nil))
    }

    func testOtherLinksAreIgnored() {
        XCTAssertNil(SsoResult.parse(URL(string: "https://example.com/sso?ticket=abc")!))
        XCTAssertNil(SsoResult.parse(URL(string: "medvault://other?ticket=abc")!))
    }
}

final class NetworkPolicyTests: XCTestCase {
    func testPrivateAddresses() {
        for ip in ["10.0.0.5", "192.168.1.20", "172.16.0.1", "172.31.255.255", "127.0.0.1", "100.64.0.1", "100.127.1.1",
                   "169.254.1.1", "::1", "fd00::1", "fe80::1", "::ffff:192.168.1.1"] {
            XCTAssertTrue(PrivateAddress.isPrivate(ip), ip)
        }
        for ip in ["8.8.8.8", "172.32.0.1", "100.128.0.1", "1.1.1.1", "2001:4860::8888", "::ffff:8.8.8.8", "nas.local"] {
            XCTAssertFalse(PrivateAddress.isPrivate(ip), ip)
        }
    }

    func testHttpsAlwaysPasses() throws {
        try CleartextPolicy.check(URL(string: "https://vault.example.com")!, sensitive: true, allowed: { _ in false })
    }

    func testHttpNeedsOptIn() {
        XCTAssertThrowsError(try CleartextPolicy.check(URL(string: "http://192.168.1.20:8000")!, sensitive: false, allowed: { _ in false }))
    }

    func testHttpToPrivateAddressWithOptIn() throws {
        try CleartextPolicy.check(URL(string: "http://192.168.1.20:8000")!, sensitive: false, allowed: { _ in true })
    }

    func testHttpToPublicAddressRefusedEvenWithOptIn() {
        XCTAssertThrowsError(try CleartextPolicy.check(URL(string: "http://8.8.8.8")!, sensitive: false, allowed: { _ in true }))
    }

    func testVaultKeyNeverOverHttp() {
        XCTAssertThrowsError(try CleartextPolicy.check(URL(string: "http://192.168.1.20")!, sensitive: true, allowed: { _ in true }))
    }

    func testPinKeyIsPerHostAndPort() {
        let a = CertPins.key(host: "NAS.local", port: 8443, fingerprint: "AB:CD")
        XCTAssertEqual(a, "nas.local:8443 AB:CD")
        XCTAssertNotEqual(a, CertPins.key(host: "nas.local", port: 443, fingerprint: "AB:CD"))
    }
}

final class APIClientTests: XCTestCase {
    private func client(_ base: String) -> APIClient {
        APIClient(baseURL: APIClient.normalize(base)!, token: { "t" }, allowHttp: { _ in false })
    }

    func testNormalize() {
        XCTAssertEqual(APIClient.normalize("nas.local:8000")?.absoluteString, "https://nas.local:8000")
        XCTAssertEqual(APIClient.normalize(" HTTPS://Vault.Example.com/ ")?.absoluteString, "https://vault.example.com")
        XCTAssertEqual(APIClient.normalize("http://192.168.1.20:8000")?.absoluteString, "http://192.168.1.20:8000")
        XCTAssertEqual(APIClient.normalize("https://example.com/medvault/")?.absoluteString, "https://example.com/medvault")
        XCTAssertNil(APIClient.normalize(""))
        XCTAssertNil(APIClient.normalize("https://user:pw@example.com"))
        XCTAssertNil(APIClient.normalize("https://example.com/?x=1"))
    }

    func testUrlBuilding() {
        let c = client("https://example.com/medvault")
        XCTAssertEqual(c.url("api/patients").absoluteString, "https://example.com/medvault/api/patients")
        XCTAssertEqual(c.url("api/activity", query: ["limit": "50", "before": nil]).absoluteString,
                       "https://example.com/medvault/api/activity?limit=50")
        XCTAssertEqual(APIClient.seg("a/b c"), "a%2Fb%20c")
    }

    func testSsoStartUrl() {
        let u = client("https://example.com").ssoStartURL(provider: "google", redirect: "medvault://sso", state: "s", challenge: "c")
        let items = URLComponents(url: u, resolvingAgainstBaseURL: false)!.queryItems!
        XCTAssertEqual(u.path, "/api/auth/sso/google/start")
        XCTAssertEqual(items.first { $0.name == "app_redirect" }?.value, "medvault://sso")
        XCTAssertEqual(items.first { $0.name == "code_challenge" }?.value, "c")
    }

    func testErrorMapping() {
        let c = client("https://example.com")
        func resp(_ code: Int) -> HTTPURLResponse {
            HTTPURLResponse(url: URL(string: "https://example.com")!, statusCode: code, httpVersion: nil, headerFields: nil)!
        }
        XCTAssertTrue(c.error(for: resp(423), data: Data(#"{"error":"Vault is locked","code":"locked"}"#.utf8)).isLocked)
        XCTAssertEqual(c.error(for: resp(400), data: Data(#"{"detail":[{"msg":"a"},{"msg":"b"}]}"#.utf8)).message, "a; b")
        XCTAssertEqual(c.error(for: resp(404), data: Data(#"{"error":"Patient not found"}"#.utf8)).message, "Patient not found")
        XCTAssertTrue(c.error(for: resp(302), data: Data()).message.contains("redirect"))
    }

    func testEncodesSnakeCaseAndOmitsNil() throws {
        let c = client("https://example.com")
        let json = String(data: try c.encoder.encode(UnlockRequest(passphrase: nil, recoveryKey: "K")), encoding: .utf8)!
        XCTAssertEqual(json, #"{"recovery_key":"K"}"#)
        let v = String(data: try c.encoder.encode(VitalInput(takenAt: "2026-12-09T07:30", spo2: 97)), encoding: .utf8)!
        XCTAssertTrue(v.contains(#""taken_at":"2026-12-09T07:30""#))
        XCTAssertTrue(v.contains(#""spo2":97"#))
    }
}

final class ModelDecodingTests: XCTestCase {
    private let decoder: APIClient = APIClient(baseURL: URL(string: "https://x")!, token: { nil }, allowHttp: { _ in false })

    func testPatientsWithMissingFields() throws {
        let data = Data(#"[{"id":"p1","name":"Alex Rivera","date_of_birth":"1980-03-04","scan_count":3,"lab_report_count":2},{"id":"p2","name":"Sam"}]"#.utf8)
        let list = try decoder.decoder.decode([Patient].self, from: data)
        XCTAssertEqual(list.count, 2)
        XCTAssertEqual(list[0].dateOfBirth, "1980-03-04")
        XCTAssertEqual(list[0].scans, 3)
        XCTAssertEqual(list[1].scans, 0)
    }

    func testFileWithNullName() throws {
        let f = try decoder.decoder.decode(VaultFile.self, from: Data(#"{"id":"f","study_id":"s","filename":null,"kind":"dicom","has_thumbnail":true,"dicom":{"Modality":"CT","Rows":512}}"#.utf8))
        XCTAssertEqual(f.name, "file")
        XCTAssertTrue(f.isDicom)
        XCTAssertTrue(f.thumbnail)
    }

    func testLabAnalyteSpark() throws {
        let a = try decoder.decoder.decode(LabAnalyte.self, from: Data(#"{"key":"glucose","name":"Glucose","latest":{"value":"98","value_num":98,"flag":null},"spark":[["2025-01-01",91],["2025-06-01",98.5]]}"#.utf8))
        XCTAssertEqual(a.sparkValues, [91, 98.5])
    }

    func testLabRowRoundTrip() throws {
        let rows = try decoder.decoder.decode([LabRow].self, from: Data(#"[{"name":"LDL","value":"130","ref_high":99,"flag":"H"}]"#.utf8))
        XCTAssertTrue(rows[0].include)
        let out = String(data: try decoder.encoder.encode(rows[0]), encoding: .utf8)!
        XCTAssertTrue(out.contains(#""ref_high":99"#))
        XCTAssertFalse(out.contains("uid"))
    }

    func testVitalsInfoLookupSurvivesKeyConversion() throws {
        let info = try decoder.decoder.decode(VitalsInfo.self, from: Data(#"{"spo2_levels":{"normal":{"label":"Normal","tone":"ok"},"very_low":{"label":"Very low","tone":"err"}}}"#.utf8))
        XCTAssertEqual(info.spo2Levels?.snake("very_low")?.label, "Very low")
        XCTAssertEqual(info.spo2Levels?.snake("normal")?.tone, "ok")
    }

    func testVitalsOverview() throws {
        let o = try decoder.decoder.decode(VitalsOverview.self, from: Data(#"{"readings":[{"id":"r1","patient_id":"p","taken_at":"2026-12-09T07:30","systolic":142,"diastolic":91,"bp_category":"stage2","temp_c":38.2,"temp_f":100.8,"temp_unit":"F"}],"latest":{"bp":null},"alerts":["blood pressure 142/91"],"avg30":{"days":30,"systolic":142.0}}"#.utf8))
        XCTAssertEqual(o.readings?.first?.systolic, 142)
        XCTAssertEqual(o.readings?.first?.tempDisplay, "100.8 °F")
        XCTAssertEqual(o.avg30?.systolic, 142)
    }

    func testActivityDetails() throws {
        let p = try decoder.decoder.decode(ActivityPage.self, from: Data(#"{"entries":[{"seq":7,"at":"2026-12-09T10:00:00Z","action":"file.upload","details":{"filename":"report.pdf","size_bytes":10}}],"next_before":7}"#.utf8))
        XCTAssertEqual(p.entries?.first?.detail("filename"), "report.pdf")
        XCTAssertEqual(p.nextBefore, 7)
    }
}

final class FormatTests: XCTestCase {
    func testCamelKey() {
        XCTAssertEqual(camelKey("very_low"), "veryLow")
        XCTAssertEqual(camelKey("normal"), "normal")
    }

    func testNumbers() {
        XCTAssertEqual(Format.number(120), "120")
        XCTAssertEqual(Format.number(37.25, digits: 1), "37.2")
        XCTAssertEqual(Format.number(-600), "-600")
    }

    func testDates() {
        XCTAssertNotNil(Format.date("2026-12-09T07:30"))
        XCTAssertNotNil(Format.date("2026-12-09"))
        XCTAssertNotNil(Format.date("2026-12-09T10:00:00.123Z"))
        XCTAssertNil(Format.date("soon"))
    }

    func testSafeName() {
        XCTAssertEqual(SecureFiles.safeName("../../etc/passwd"), "file.._.._etc_passwd")
        XCTAssertEqual(SecureFiles.safeName("report.pdf"), "report.pdf")
    }
}

final class MultipartTests: XCTestCase {
    func testBody() throws {
        let src = SecureFiles.tempURL(ext: "txt")
        try SecureFiles.write(Data("hello".utf8), to: src)
        defer { try? FileManager.default.removeItem(at: src) }
        let out = try Multipart.write(parts: [UploadPart(filename: "a\"b.txt", contentType: "text/plain", url: src)], kind: "report", boundary: "B")
        defer { try? FileManager.default.removeItem(at: out) }
        let body = String(data: try Data(contentsOf: out), encoding: .utf8)!
        XCTAssertEqual(body, "--B\r\nContent-Disposition: form-data; name=\"kind\"\r\n\r\nreport\r\n--B\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a'b.txt\"\r\nContent-Type: text/plain\r\n\r\nhello\r\n--B--\r\n")
    }
}
