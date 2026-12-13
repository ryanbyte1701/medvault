import CryptoKit
import Foundation
import HealthKit
import Observation

/// A vital sign read from Apple Health, before it is summarized for the server.
struct HealthSample: Equatable {
    enum Value: Equatable {
        case bloodPressure(systolic: Int, diastolic: Int)
        case spo2(percent: Double)
        case temperature(celsius: Double, site: String?)
        case restingHeartRate(bpm: Int)
    }

    /// The HealthKit sample's UUID.
    let id: String
    /// Local wall-clock time where it was measured, "2026-12-09T07:30".
    let time: String
    let value: Value
    /// The app that wrote it to Apple Health ("Health", "Oura", "Withings"...).
    var app: String?
    var device: String?

    var day: String { String(time.prefix(10)) }
}

/// Turns Apple Health samples into the readings the server keeps, by the same rules as the
/// server's Apple Health export import and the Android app's Health Connect sync:
///  - blood pressure and body temperature: every reading;
///  - SpO2: each spot check when an app has `spotSpo2PerDay` or fewer in a day, else one daily
///    average for that app (watches and rings measure all night);
///  - resting heart rate: one daily value per app, merged into that day's daily reading.
enum VitalsMapper {
    static let spotSpo2PerDay = 4

    static func summarize(_ samples: [HealthSample]) -> [SyncReading] {
        var out: [SyncReading] = []
        var spo2: [String: [HealthSample]] = [:]
        var rhr: [String: [HealthSample]] = [:]
        var order: [String] = []
        func key(_ s: HealthSample) -> String { s.day + "\u{1F}" + (s.app ?? "") }

        for s in samples {
            switch s.value {
            case .bloodPressure(let sys, let dia):
                guard sys > dia else { continue }
                out.append(SyncReading(externalId: s.id, takenAt: s.time, systolic: sys, diastolic: dia, device: s.device, app: s.app))
            case .temperature(let c, let site):
                out.append(SyncReading(externalId: s.id, takenAt: s.time, temp: (c * 100).rounded() / 100, tempUnit: "C",
                                       tempSite: site, device: s.device, app: s.app))
            case .spo2:
                if spo2[key(s)] == nil && rhr[key(s)] == nil { order.append(key(s)) }
                spo2[key(s), default: []].append(s)
            case .restingHeartRate:
                if spo2[key(s)] == nil && rhr[key(s)] == nil { order.append(key(s)) }
                rhr[key(s), default: []].append(s)
            }
        }

        for k in order {
            let first = (spo2[k] ?? rhr[k] ?? [])[0]
            var daily = SyncReading(externalId: dailyId(day: first.day, app: first.app), takenAt: "\(first.day)T00:00",
                                    device: first.device, app: first.app, kind: "daily")
            var hasDaily = false
            if let list = spo2[k] {
                let values = list.compactMap { s -> Double? in if case .spo2(let p) = s.value { return p } else { return nil } }
                if list.count <= spotSpo2PerDay {
                    for (s, v) in zip(list, values) {
                        out.append(SyncReading(externalId: s.id, takenAt: s.time, spo2: Int(v.rounded()), device: s.device, app: s.app))
                    }
                } else {
                    daily.spo2 = Int((values.reduce(0, +) / Double(values.count)).rounded())
                    daily.spo2Min = Int((values.min() ?? 0).rounded())
                    daily.spo2Samples = values.count
                    hasDaily = true
                }
            }
            if let list = rhr[k] {
                let values = list.compactMap { s -> Double? in if case .restingHeartRate(let b) = s.value { return Double(b) } else { return nil } }
                daily.pulse = Int((values.reduce(0, +) / Double(values.count)).rounded())
                hasDaily = true
            }
            if hasDaily { out.append(daily) }
        }
        return out.sorted { $0.takenAt < $1.takenAt }
    }

    /// Stable per day and app, so a later sync updates the day's average instead of adding one.
    static func dailyId(day: String, app: String?) -> String {
        let digest = SHA256.hash(data: Data("healthkit|\(app ?? "")".utf8))
        return "daily|\(day)|" + digest.map { String(format: "%02x", $0) }.joined().prefix(32)
    }
}

/// Reads blood pressure, SpO2, body temperature and resting heart rate from Apple Health and sends
/// them to one patient's Vitals. Everything that writes those to Apple Health counts: Apple Watch,
/// Oura, Withings, OMRON connect, Qardio, Ultrahuman, RingConn and others.
///
/// Read only: MedVault never writes to Apple Health. Nothing read is stored on the device; it
/// goes straight to the server, which dedupes, so a sync can always be repeated. The sync runs
/// when you open the app (iOS only lets apps read Apple Health while the device is unlocked).
@Observable
final class HealthSync {
    static let shared = HealthSync()

    struct Settings: Codable, Equatable {
        var patientId: String
        var patientName: String
        var auto: Bool = true
        var lastSync: Date?
        var lastResult: String?
        var lastError: String?
    }

    private(set) var settings: Settings?
    private(set) var running = false

    private let store = HKHealthStore()
    private static let keychainKey = "health-sync"
    private static let batch = 5_000

    private static var readTypes: Set<HKObjectType> {
        [HKQuantityType(.bloodPressureSystolic), HKQuantityType(.bloodPressureDiastolic), HKQuantityType(.oxygenSaturation),
         HKQuantityType(.bodyTemperature), HKQuantityType(.restingHeartRate)]
    }

    init() {
        if let data = Keychain.data(Self.keychainKey) {
            settings = try? JSONDecoder().decode(Settings.self, from: data)
        }
    }

    var available: Bool { HKHealthStore.isHealthDataAvailable() }

    private func save(_ s: Settings?) {
        settings = s
        Keychain.set(s.flatMap { try? JSONEncoder().encode($0) }, for: Self.keychainKey)
    }

    /// Asks for read access. iOS shows its sheet only the first time; after that, changes are made
    /// in the Health app (and iOS never tells an app which types were refused).
    func requestAccess() async throws {
        try await store.requestAuthorization(toShare: [], read: Self.readTypes)
    }

    func link(patientId: String, patientName: String) {
        if settings?.patientId == patientId {
            settings?.patientName = patientName
            save(settings)
        } else {
            // Another patient starts over: their record has none of this device's history yet.
            save(Settings(patientId: patientId, patientName: patientName))
        }
    }

    func setAuto(_ on: Bool) {
        guard var s = settings else { return }
        s.auto = on
        save(s)
    }

    /// Stops syncing. Readings already sent stay in the patient's record.
    func unlink() { save(nil) }

    /// Syncs when automatic sync is on and the last one was over an hour ago.
    /// Returns true when something new reached the server.
    @discardableResult
    func syncIfDue(api: APIClient) async -> Bool {
        guard let s = settings, s.auto, available, !running else { return false }
        if let last = s.lastSync, Date().timeIntervalSince(last) < 3600 { return false }
        if case .success(let message) = await syncNow(api: api) {
            return message != "Up to date" && message != "No new vitals in Apple Health"
        }
        return false
    }

    /// Reads the last year on the first sync (or when asked), afterwards from two days before the
    /// previous sync so daily averages that grew overnight are brought up to date. Returns a
    /// short result for the screen, or throws with a message.
    @discardableResult
    func syncNow(api: APIClient, fullHistory: Bool = false) async -> Result<String, Error> {
        guard let s = settings else { return .failure(SyncError("Choose a patient to sync to first.")) }
        guard available else { return .failure(SyncError("Apple Health isn't available on this device.")) }
        guard !running else { return .failure(SyncError("A sync is already running.")) }
        await MainActor.run { running = true }
        defer { Task { @MainActor in self.running = false } }

        let now = Date()
        let start: Date = (!fullHistory ? s.lastSync?.addingTimeInterval(-2 * 86400) : nil)
            ?? Calendar.current.date(byAdding: .day, value: -365, to: now)!
        do {
            let samples = try await read(from: start, to: now)
            let readings = VitalsMapper.summarize(samples)
            var added = 0, updated = 0
            var i = 0
            while i < readings.count {
                let chunk = Array(readings[i..<min(i + Self.batch, readings.count)])
                let r = try await api.syncVitals(patient: s.patientId, VitalsSyncRequest(source: "healthkit", readings: chunk))
                added += r.added ?? 0
                updated += r.updated ?? 0
                i += Self.batch
            }
            let message: String
            if readings.isEmpty {
                message = "No new vitals in Apple Health"
            } else if added + updated == 0 {
                message = "Up to date"
            } else {
                let parts = [added > 0 ? "\(added) new" : nil, updated > 0 ? "\(updated) updated" : nil].compactMap { $0 }
                message = parts.joined(separator: ", ") + (added + updated == 1 ? " reading" : " readings")
            }
            await MainActor.run {
                if var cur = settings, cur.patientId == s.patientId {
                    cur.lastSync = now
                    cur.lastResult = message
                    cur.lastError = nil
                    save(cur)
                }
            }
            return .success(message)
        } catch {
            let text = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            await MainActor.run {
                if var cur = settings, cur.patientId == s.patientId {
                    cur.lastError = text
                    save(cur)
                }
            }
            return .failure(error)
        }
    }

    struct SyncError: LocalizedError {
        let message: String
        init(_ message: String) { self.message = message }
        var errorDescription: String? { message }
    }

    // MARK: Reading Apple Health

    private func read(from start: Date, to end: Date) async throws -> [HealthSample] {
        let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
        var out: [HealthSample] = []

        let bp = HKSampleQueryDescriptor(
            predicates: [.correlationSample(type: HKCorrelationType(.bloodPressure), predicate: predicate)], sortDescriptors: [])
        for c in try await bp.result(for: store) {
            guard let sys = c.objects(for: HKQuantityType(.bloodPressureSystolic)).first as? HKQuantitySample,
                  let dia = c.objects(for: HKQuantityType(.bloodPressureDiastolic)).first as? HKQuantitySample else { continue }
            let mmHg = HKUnit.millimeterOfMercury()
            out.append(HealthSample(id: c.uuid.uuidString, time: Self.localTime(c), value: .bloodPressure(
                systolic: Int(sys.quantity.doubleValue(for: mmHg).rounded()), diastolic: Int(dia.quantity.doubleValue(for: mmHg).rounded())),
                app: Self.app(c), device: Self.device(c)))
        }

        for s in try await quantities(.oxygenSaturation, predicate) {
            let pct = s.quantity.doubleValue(for: .percent()) * 100
            guard (50...100).contains(pct) else { continue }
            out.append(HealthSample(id: s.uuid.uuidString, time: Self.localTime(s), value: .spo2(percent: pct),
                                    app: Self.app(s), device: Self.device(s)))
        }

        for s in try await quantities(.bodyTemperature, predicate) {
            let site = Self.site(s)
            // Finger and toe readings from rings are skin temperature, not body temperature.
            if site == "skin" { continue }
            out.append(HealthSample(id: s.uuid.uuidString, time: Self.localTime(s),
                                    value: .temperature(celsius: s.quantity.doubleValue(for: .degreeCelsius()), site: site),
                                    app: Self.app(s), device: Self.device(s)))
        }

        let bpm = HKUnit.count().unitDivided(by: .minute())
        for s in try await quantities(.restingHeartRate, predicate) {
            let v = s.quantity.doubleValue(for: bpm)
            guard (20...250).contains(v) else { continue }
            out.append(HealthSample(id: s.uuid.uuidString, time: Self.localTime(s), value: .restingHeartRate(bpm: Int(v.rounded())),
                                    app: Self.app(s), device: Self.device(s)))
        }
        return out
    }

    private func quantities(_ id: HKQuantityTypeIdentifier, _ predicate: NSPredicate) async throws -> [HKQuantitySample] {
        let d = HKSampleQueryDescriptor(predicates: [.quantitySample(type: HKQuantityType(id), predicate: predicate)], sortDescriptors: [])
        return try await d.result(for: store)
    }

    /// The wall-clock time where it was measured (the sample's own time zone when it has one).
    static func localTime(_ s: HKSample) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm"
        f.timeZone = (s.metadata?[HKMetadataKeyTimeZone] as? String).flatMap(TimeZone.init(identifier:)) ?? .current
        return f.string(from: s.startDate)
    }

    private static func app(_ s: HKSample) -> String? {
        let name = s.sourceRevision.source.name.trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? nil : String(name.prefix(80))
    }

    private static func device(_ s: HKSample) -> String? {
        guard let d = s.device else { return nil }
        let name = d.name ?? d.model
        return name.map { String($0.prefix(120)) }
    }

    /// HealthKit's sensor location as the server's temperature site; "skin" for finger and toe.
    static func site(_ s: HKSample) -> String? {
        guard let raw = (s.metadata?[HKMetadataKeyBodyTemperatureSensorLocation] as? NSNumber)?.intValue,
              let loc = HKBodyTemperatureSensorLocation(rawValue: raw) else { return nil }
        switch loc {
        case .armpit: return "armpit"
        case .ear, .earDrum: return "ear"
        case .mouth: return "oral"
        case .rectum: return "rectal"
        case .forehead, .temporalArtery: return "forehead"
        case .finger, .toe: return "skin"
        default: return nil
        }
    }
}
