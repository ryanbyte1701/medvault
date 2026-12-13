import Foundation

// Wire models for the MedVault server API. Keys are snake_case on the wire; the API client's
// decoder converts them, so `date_of_birth` arrives as `dateOfBirth`. Anything the server may
// leave out is optional, so one odd record can't break a whole list.

// MARK: - Auth and status

struct LoginRequest: Encodable {
    let username: String
    let password: String
    /// Proof this app signed in to the account before; lets the server skip its account lockout.
    let device: String?
}

struct LoginResponse: Decodable {
    let token: String
    let expiresAt: String?
    /// False means the vault is locked: ask for the passphrase.
    let unlocked: Bool?
    /// Device token to keep and send back on the next password sign-in.
    let device: String?
}

struct SsoProvider: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let preset: String?
}

struct SsoExchangeRequest: Encodable {
    let ticket: String
    let codeVerifier: String
}

struct ServerStatus: Decodable {
    var setupComplete: Bool?
    var unlocked: Bool?
    var authenticated: Bool?
    var username: String?
    var vaultId: String?
    var fingerprint: String?
    var version: String?
    /// False when the server only allows single sign-on.
    var localLogin: Bool?
    var sso: [SsoProvider]?

    var isSetUp: Bool { setupComplete ?? true }
    var isUnlocked: Bool { unlocked ?? true }
    var allowsPassword: Bool { localLogin ?? true }
    var providers: [SsoProvider] { sso ?? [] }
}

struct UnlockRequest: Encodable {
    let passphrase: String?
    let recoveryKey: String?
}

struct ErrorBody: Decodable {
    let error: String?
    let code: String?
}

// MARK: - Patients, studies, files

struct Patient: Decodable, Identifiable, Hashable {
    let id: String
    var name: String
    var dateOfBirth: String?
    var sex: String?
    var mrn: String?
    var notes: String?
    var studyCount: Int?
    /// Imaging studies only (without the ones that just hold a lab report's PDF).
    var scanCount: Int?
    var labReportCount: Int?
    var labDraftCount: Int?

    var scans: Int { scanCount ?? studyCount ?? 0 }
    var labs: Int { labReportCount ?? 0 }
}

struct PatientInput: Encodable {
    var name: String
    var dateOfBirth: String?
    var sex: String?
    var mrn: String?
    var notes: String?
}

struct Study: Decodable, Identifiable, Hashable {
    let id: String
    let patientId: String
    var title: String
    var modality: String?
    var studyDate: String?
    var facility: String?
    var description: String?
    var fileCount: Int?
    var createdAt: String?
}

struct StudyInput: Encodable {
    var title: String
    var modality: String?
    var studyDate: String?
    var facility: String?
    var description: String?
}

enum FileKind: String, CaseIterable, Identifiable {
    case image, report, dicom, other
    var id: String { rawValue }
    var label: String {
        switch self {
        case .image: return "Image"
        case .report: return "Report"
        case .dicom: return "DICOM"
        case .other: return "Other"
        }
    }
}

struct VaultFile: Decodable, Identifiable, Hashable {
    let id: String
    let studyId: String?
    var filename: String?
    var contentType: String?
    var sizeBytes: Int64?
    var kind: String?
    var uploadedAt: String?
    var hasThumbnail: Bool?
    var dicom: JSONValue?
    /// The server already had these exact bytes in the study and skipped storing a copy.
    var duplicate: Bool?

    var name: String { (filename?.isEmpty == false ? filename : nil) ?? "file" }
    var type: String { contentType ?? "application/octet-stream" }
    var fileKind: FileKind { FileKind(rawValue: kind ?? "") ?? .other }
    var isDicom: Bool { fileKind == .dicom || type == "application/dicom" }
    var isImage: Bool { fileKind == .image || type.hasPrefix("image/") }
    var isPdf: Bool { type == "application/pdf" || name.lowercased().hasSuffix(".pdf") }
    var thumbnail: Bool { hasThumbnail ?? false }
}

struct ImportResult: Decodable {
    var studies: [Study]?
    var files: [VaultFile]?
}

/// A server-rendered DICOM frame and the window/level the server used.
struct RenderedImage {
    let data: Data
    let center: Double
    let width: Double
    let defaultCenter: Double?
    let defaultWidth: Double?
    let min: Double?
    let max: Double?
    let frames: Int
    let frame: Int
    let rgb: Bool
    let modality: String?
}

// MARK: - Activity

struct ActivityEntry: Decodable, Identifiable, Hashable {
    let seq: Int64
    let at: String
    let action: String
    var label: String?
    var category: String?
    var outcome: String?
    var userId: String?
    var username: String?
    var patientId: String?
    var patientName: String?
    var studyId: String?
    var studyTitle: String?
    var client: String?
    var ip: String?
    var details: JSONValue?

    var id: Int64 { seq }
    var failed: Bool { outcome != nil && outcome != "ok" }
    func detail(_ key: String) -> String? { details?[key]?.stringValue }
}

struct ActivityPage: Decodable {
    var entries: [ActivityEntry]?
    var nextBefore: Int64?
}

// MARK: - LabsVault

struct LabCatalogEntry: Decodable, Hashable, Identifiable {
    let key: String
    let name: String
    var loinc: String?
    var panel: String?
    var id: String { key }
}

struct LabInfo: Decodable {
    var ocr: Bool?
    var catalog: [LabCatalogEntry]?
}

struct LabPoint: Decodable, Hashable {
    var id: String?
    var reportId: String?
    var date: String?
    var value: String?
    var valueNum: Double?
    var unit: String?
    var refLow: Double?
    var refHigh: Double?
    var refText: String?
    var flag: String?
    var source: String?
    var labName: String?
}

struct LabAnalyte: Decodable, Identifiable, Hashable {
    let key: String
    let name: String
    var loinc: String?
    var panel: String?
    var unit: String?
    var count: Int?
    var latest: LabPoint
    /// `[[date, number], ...]` oldest first.
    var spark: [[JSONValue]]?

    var id: String { key }
    var sparkValues: [Double] { (spark ?? []).compactMap { $0.count > 1 ? $0[1].doubleValue : nil } }
}

struct LabSeries: Decodable {
    let key: String
    let name: String
    var loinc: String?
    var units: [String]?
    var points: [LabPoint]?
}

/// A result row of a lab report, parsed from a PDF (draft) or saved.
struct LabRow: Codable, Hashable, Identifiable {
    var uid = UUID()
    var name: String = ""
    var value: String = ""
    var analyte: String?
    var catalog: Bool?
    var panel: String?
    var unit: String?
    var refLow: Double?
    var refHigh: Double?
    var refText: String?
    var flag: String?
    var prevValue: String?
    var prevDate: String?
    var confidence: String?
    var source: String?
    var include: Bool = true

    var id: UUID { uid }

    enum CodingKeys: String, CodingKey {
        case name, value, analyte, catalog, panel, unit, refLow, refHigh, refText, flag, prevValue, prevDate,
             confidence, source, include
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        value = (try? c.decodeIfPresent(String.self, forKey: .value)) ?? ""
        analyte = try? c.decodeIfPresent(String.self, forKey: .analyte)
        catalog = try? c.decodeIfPresent(Bool.self, forKey: .catalog)
        panel = try? c.decodeIfPresent(String.self, forKey: .panel)
        unit = try? c.decodeIfPresent(String.self, forKey: .unit)
        refLow = try? c.decodeIfPresent(Double.self, forKey: .refLow)
        refHigh = try? c.decodeIfPresent(Double.self, forKey: .refHigh)
        refText = try? c.decodeIfPresent(String.self, forKey: .refText)
        flag = try? c.decodeIfPresent(String.self, forKey: .flag)
        prevValue = try? c.decodeIfPresent(String.self, forKey: .prevValue)
        prevDate = try? c.decodeIfPresent(String.self, forKey: .prevDate)
        confidence = try? c.decodeIfPresent(String.self, forKey: .confidence)
        source = try? c.decodeIfPresent(String.self, forKey: .source)
        include = (try? c.decodeIfPresent(Bool.self, forKey: .include)) ?? true
    }
}

struct LabReport: Decodable, Identifiable, Hashable {
    let id: String
    let patientId: String
    var status: String?
    var lab: String?
    var labName: String?
    var collected: String?
    var reported: String?
    var orderingProvider: String?
    var fileId: String?
    var filename: String?
    var method: String?
    var resultCount: Int?
    var flaggedCount: Int?
    var rows: [LabRow]?
    var warnings: [String]?
    var duplicate: Bool?

    var isDraft: Bool { (status ?? "draft") == "draft" }
}

struct LabReportUpdate: Encodable {
    var lab: String?
    var collected: String?
    var reported: String?
    var orderingProvider: String?
    var rows: [LabRow]?
    var save: Bool
    var importPrevious: Bool = true
}

// MARK: - Vitals

struct VitalReading: Decodable, Identifiable, Hashable {
    let id: String
    let patientId: String?
    var takenAt: String?
    var systolic: Int?
    var diastolic: Int?
    var pulse: Int?
    var spo2: Int?
    var tempC: Double?
    var tempF: Double?
    var tempUnit: String?
    var arm: String?
    var position: String?
    var tempSite: String?
    var notes: String?
    var bpCategory: String?
    var spo2Level: String?
    var tempLevel: String?
    var pulseLevel: String?
    var createdAt: String?
    /// "manual", "healthkit", "health_connect", an import... (servers with wearable import).
    var source: String?
    /// The app that recorded it, such as "Oura" or "Health" (wearable imports).
    var app: String?
    var device: String?
    /// "daily" for a day's average (overnight SpO2, resting heart rate).
    var kind: String?
    var spo2Min: Int?

    var isDaily: Bool { kind == "daily" }

    /// The temperature the way it was entered (°C or °F).
    var tempDisplay: String? {
        guard let c = tempC else { return nil }
        if tempUnit == "F" { return "\(Format.number(tempF ?? c * 9 / 5 + 32, digits: 1)) °F" }
        return "\(Format.number(c, digits: 1)) °C"
    }
}

struct VitalsLatest: Decodable {
    var bp: VitalReading?
    var pulse: VitalReading?
    var spo2: VitalReading?
    var temp: VitalReading?
}

struct VitalsAverages: Decodable {
    var days: Int?
    var systolic: Double?
    var diastolic: Double?
    var pulse: Double?
    var spo2: Double?
    var tempC: Double?
    var bpCount: Int?
    var count: Int?
    var bpCategory: String?
}

struct VitalsOverview: Decodable {
    var readings: [VitalReading]?
    var latest: VitalsLatest?
    var alerts: [String]?
    var avg30: VitalsAverages?
}

struct VitalLevel: Decodable, Hashable {
    let label: String
    let tone: String
}

struct VitalsInfo: Decodable {
    var arms: [String: String]?
    var positions: [String: String]?
    var tempSites: [String: String]?
    var bpCategories: [String: VitalLevel]?
    var spo2Levels: [String: VitalLevel]?
    var tempLevels: [String: VitalLevel]?
    var pulseLevels: [String: VitalLevel]?
    var ranges: [String: String]?
}

struct VitalInput: Encodable {
    var takenAt: String
    var systolic: Int?
    var diastolic: Int?
    var pulse: Int?
    var spo2: Int?
    var temp: Double?
    var tempUnit: String?
    var arm: String?
    var position: String?
    var tempSite: String?
    var notes: String?
}

/// One reading for `POST /api/patients/{id}/vitals/sync`. The server dedupes by `externalId`,
/// so a sync can always be repeated.
struct SyncReading: Encodable, Equatable {
    var externalId: String
    var takenAt: String
    var systolic: Int?
    var diastolic: Int?
    var pulse: Int?
    var spo2: Int?
    var temp: Double?
    var tempUnit: String?
    var tempSite: String?
    var arm: String?
    var position: String?
    var device: String?
    var app: String?
    var kind: String?
    var spo2Min: Int?
    var spo2Samples: Int?
}

struct VitalsSyncRequest: Encodable {
    let source: String
    let readings: [SyncReading]
}

struct VitalsSyncResult: Decodable {
    var added: Int?
    var updated: Int?
    var unchanged: Int?
    var duplicate: Int?
    var ignored: Int?
    var invalid: Int?
}

// MARK: - Preferences shared with the web app

struct ServerPrefs: Codable {
    var theme: String?
    var darkColor: String?
}

// MARK: - Arbitrary JSON

/// Any JSON value, for the few fields whose shape varies (DICOM tags, activity details).
enum JSONValue: Codable, Hashable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let b = try? c.decode(Bool.self) { self = .bool(b) }
        else if let n = try? c.decode(Double.self) { self = .number(n) }
        else if let s = try? c.decode(String.self) { self = .string(s) }
        else if let a = try? c.decode([JSONValue].self) { self = .array(a) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let s): try c.encode(s)
        case .number(let n): try c.encode(n)
        case .bool(let b): try c.encode(b)
        case .object(let o): try c.encode(o)
        case .array(let a): try c.encode(a)
        case .null: try c.encodeNil()
        }
    }

    subscript(key: String) -> JSONValue? {
        if case .object(let o) = self { return o.snake(key) }
        return nil
    }

    var stringValue: String? {
        switch self {
        case .string(let s): return s
        case .number(let n): return Format.number(n, digits: 6)
        case .bool(let b): return b ? "true" : "false"
        default: return nil
        }
    }

    var doubleValue: Double? {
        switch self {
        case .number(let n): return n
        case .string(let s): return Double(s)
        default: return nil
        }
    }
}
