import XCTest
@testable import MedVault

final class VitalsMapperTests: XCTestCase {
    func testBloodPressureAndTemperatureAreKeptAsIs() {
        let out = VitalsMapper.summarize([
            HealthSample(id: "bp1", time: "2026-11-20T07:31", value: .bloodPressure(systolic: 128, diastolic: 84), app: "Health", device: "OMRON Evolv"),
            HealthSample(id: "bad", time: "2026-11-20T08:00", value: .bloodPressure(systolic: 80, diastolic: 120)),
            HealthSample(id: "t1", time: "2026-11-22T21:15", value: .temperature(celsius: 38.4444, site: "oral"), app: "Withings"),
        ])
        XCTAssertEqual(out.count, 2)
        XCTAssertEqual(out[0].externalId, "bp1")
        XCTAssertEqual(out[0].takenAt, "2026-11-20T07:31")
        XCTAssertEqual(out[0].systolic, 128)
        XCTAssertEqual(out[0].device, "OMRON Evolv")
        XCTAssertEqual(out[1].temp, 38.44)
        XCTAssertEqual(out[1].tempUnit, "C")
        XCTAssertEqual(out[1].tempSite, "oral")
    }

    func testNightlySpo2BecomesADailyAverageMergedWithRestingHeartRate() {
        let values = [95.0, 96.0, 97.0, 93.0, 99.0, 96.0]
        let night = values.enumerated().map { i, v in
            HealthSample(id: "s\(i)", time: "2026-11-20T0\(i):00", value: .spo2(percent: v), app: "Oura")
        }
        let out = VitalsMapper.summarize(night + [
            HealthSample(id: "r1", time: "2026-11-20T08:00", value: .restingHeartRate(bpm: 57), app: "Oura"),
            HealthSample(id: "r2", time: "2026-11-20T20:00", value: .restingHeartRate(bpm: 59), app: "Oura"),
            HealthSample(id: "spot", time: "2026-11-21T12:00", value: .spo2(percent: 97.4), app: "Apple Watch"),
        ])
        XCTAssertEqual(out.count, 2)
        let d = out.first { $0.kind == "daily" }!
        XCTAssertEqual(d.takenAt, "2026-11-20T00:00")
        XCTAssertEqual(d.spo2, 96)
        XCTAssertEqual(d.spo2Min, 93)
        XCTAssertEqual(d.spo2Samples, 6)
        XCTAssertEqual(d.pulse, 58)
        XCTAssertEqual(d.app, "Oura")
        XCTAssertTrue(d.externalId.hasPrefix("daily|2026-11-20|"))
        let spot = out.first { $0.kind == nil }!
        XCTAssertEqual(spot.externalId, "spot")
        XCTAssertEqual(spot.spo2, 97)
        XCTAssertNil(spot.spo2Min)
    }

    func testFewSpo2ReadingsStaySpotChecks() {
        let out = VitalsMapper.summarize((0..<4).map {
            HealthSample(id: "s\($0)", time: "2026-11-20T1\($0):00", value: .spo2(percent: 97), app: "Apple Watch")
        })
        XCTAssertEqual(out.count, 4)
        XCTAssertTrue(out.allSatisfy { $0.kind == nil })
    }

    func testDailyIdsAreStableAndPerApp() {
        XCTAssertEqual(VitalsMapper.dailyId(day: "2026-11-20", app: "Oura"), VitalsMapper.dailyId(day: "2026-11-20", app: "Oura"))
        XCTAssertNotEqual(VitalsMapper.dailyId(day: "2026-11-20", app: "Oura"), VitalsMapper.dailyId(day: "2026-11-20", app: "Withings"))
        XCTAssertNotEqual(VitalsMapper.dailyId(day: "2026-11-20", app: "Oura"), VitalsMapper.dailyId(day: "2026-11-21", app: "Oura"))
        XCTAssertEqual(VitalsMapper.dailyId(day: "2026-11-20", app: "Oura").count, "daily|2026-11-20|".count + 32)
    }

    func testSyncRequestEncoding() throws {
        let api = APIClient(baseURL: URL(string: "https://x")!, token: { nil }, allowHttp: { _ in false })
        let body = VitalsSyncRequest(source: "healthkit", readings: [
            SyncReading(externalId: "daily|2026-11-20|ab", takenAt: "2026-11-20T00:00", pulse: 58, spo2: 96, kind: "daily", spo2Min: 93, spo2Samples: 6),
        ])
        let json = String(data: try api.encoder.encode(body), encoding: .utf8)!
        for part in [#""source":"healthkit""#, #""external_id":"daily|2026-11-20|ab""#, #""spo2_min":93"#, #""spo2_samples":6"#, #""kind":"daily""#] {
            XCTAssertTrue(json.contains(part), part)
        }
        XCTAssertFalse(json.contains("systolic"))
    }

    func testSyncedReadingDecodes() throws {
        let api = APIClient(baseURL: URL(string: "https://x")!, token: { nil }, allowHttp: { _ in false })
        let r = try api.decoder.decode(VitalReading.self, from: Data(#"{"id":"r","taken_at":"2026-11-20T00:00","spo2":96,"spo2_min":93,"kind":"daily","source":"healthkit","app":"Oura"}"#.utf8))
        XCTAssertTrue(r.isDaily)
        XCTAssertEqual(r.spo2Min, 93)
        XCTAssertEqual(r.app, "Oura")
    }
}
