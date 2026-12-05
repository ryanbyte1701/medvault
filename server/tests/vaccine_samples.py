"""Fictional vaccination records in the formats people get them in (no real data)."""
import base64
import json
import zlib

from dental_samples import _pdf


def card_pdf() -> bytes:
    """A COVID-19 vaccination record card as typed by a pharmacy, plus a flu shot."""
    lines = [
        (50, 750, "COVID-19 Vaccination Record Card", 14),
        (50, 728, "Last Name: Doe      First Name: Jane", 9),
        (50, 714, "Date of birth: 04/02/1980", 9),
        (50, 690, "Vaccine", 9), (140, 690, "Product Name/Manufacturer Lot Number", 9), (340, 690, "Date", 9), (420, 690, "Healthcare Professional or Clinic Site", 9),
        (50, 672, "1st Dose COVID-19", 9), (160, 672, "Pfizer EN6201", 9), (340, 672, "01/12/21", 9), (420, 672, "CVS Pharmacy #4410", 9),
        (50, 656, "2nd Dose COVID-19", 9), (160, 656, "Pfizer EL9269", 9), (340, 656, "02/02/21", 9), (420, 656, "CVS Pharmacy #4410", 9),
        (50, 640, "Other", 9), (160, 640, "Moderna 039K20A", 9), (340, 640, "11/03/21", 9), (420, 640, "Walgreens #9921", 9),
        (50, 610, "Flu shot (Fluzone High-Dose) Lot UT7834AA  10/04/2025  Sanofi  Desert Family Medicine", 9),
        (50, 594, "Next dose due: 09/01/2026", 9),
    ]
    return _pdf(lines)


def registry_pdf() -> bytes:
    """A state immunization registry printout with a forecast section."""
    lines = [
        (50, 750, "Arizona State Immunization Information System", 13),
        (50, 732, "Official Immunization Record", 11),
        (50, 716, "Patient: DOE, JANE      DOB: 04/02/1980", 9),
        (50, 690, "Immunization History", 11),
        (50, 672, "Vaccine Group", 9), (180, 672, "Date Administered", 9), (300, 672, "Series", 9), (360, 672, "Vaccine", 9),
        (50, 656, "Td/Tdap", 9), (180, 656, "08/15/2016", 9), (300, 656, "Booster", 9), (360, 656, "Tdap (Boostrix)", 9),
        (50, 640, "Hep B", 9), (180, 640, "09/01/1998", 9), (300, 640, "1", 9), (360, 640, "Engerix-B", 9),
        (50, 624, "Hep B", 9), (180, 624, "10/01/1998", 9), (300, 624, "2", 9), (360, 624, "Engerix-B", 9),
        (50, 608, "MMR", 9), (180, 608, "05/10/1981", 9), (300, 608, "1", 9), (360, 608, "M-M-R II", 9),
        (50, 592, "Zoster", 9), (180, 592, "03/03/2026", 9), (300, 592, "1", 9), (360, 592, "Shingrix", 9),
        (50, 560, "Recommended Vaccines", 11),
        (50, 544, "Hep B", 9), (180, 544, "Due now", 9), (300, 544, "3", 9), (360, 544, "04/01/1999", 9),
    ]
    return _pdf(lines)


def fhir_bundle() -> bytes:
    return json.dumps({"resourceType": "Bundle", "type": "collection", "entry": [
        {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"family": "Doe", "given": ["Jane"]}], "birthDate": "1980-04-02"}},
        {"resource": {"resourceType": "Immunization", "id": "i1", "status": "completed",
                      "vaccineCode": {"coding": [{"system": "http://hl7.org/fhir/sid/cvx", "code": "187", "display": "zoster recombinant"}]},
                      "occurrenceDateTime": "2026-05-04T10:00:00-07:00", "lotNumber": "x7k2m", "manufacturer": {"display": "GlaxoSmithKline"},
                      "site": {"coding": [{"code": "LA", "display": "Left arm"}]}, "route": {"coding": [{"code": "IM"}]},
                      "performer": [{"actor": {"display": "Banner Pharmacy"}}], "protocolApplied": [{"doseNumberPositiveInt": 2}]}},
        {"resource": {"resourceType": "Immunization", "id": "i2", "status": "not-done",
                      "vaccineCode": {"coding": [{"system": "http://hl7.org/fhir/sid/cvx", "code": "33"}]}, "occurrenceDateTime": "2026-05-04"}},
    ]}).encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def shc_jws() -> str:
    bundle = {"resourceType": "Bundle", "type": "collection", "entry": [
        {"fullUrl": "resource:0", "resource": {"resourceType": "Patient", "name": [{"family": "Doe", "given": ["Jane"]}], "birthDate": "1980-04-02"}},
        {"fullUrl": "resource:1", "resource": {"resourceType": "Immunization", "status": "completed",
                                               "vaccineCode": {"coding": [{"system": "http://hl7.org/fhir/sid/cvx", "code": "208"}]},
                                               "patient": {"reference": "resource:0"}, "occurrenceDateTime": "2021-01-12", "lotNumber": "EN6201",
                                               "performer": [{"actor": {"display": "CVS Pharmacy"}}]}},
        {"fullUrl": "resource:2", "resource": {"resourceType": "Immunization", "status": "completed",
                                               "vaccineCode": {"coding": [{"system": "http://hl7.org/fhir/sid/cvx", "code": "208"}]},
                                               "patient": {"reference": "resource:0"}, "occurrenceDateTime": "2021-02-02", "lotNumber": "EL9269",
                                               "performer": [{"actor": {"display": "CVS Pharmacy"}}]}},
    ]}
    payload = {"iss": "https://example.org/issuer", "nbf": 1610000000, "vc": {"type": ["https://smarthealth.cards#health-card"], "credentialSubject": {"fhirVersion": "4.0.1", "fhirBundle": bundle}}}
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = c.compress(json.dumps(payload, separators=(",", ":")).encode()) + c.flush()
    return ".".join([_b64(json.dumps({"alg": "ES256", "zip": "DEF", "kid": "test"}).encode()), _b64(raw), _b64(b"not-a-real-signature")])


def shc_file() -> bytes:
    return json.dumps({"verifiableCredential": [shc_jws()]}).encode()


def shc_qr_text() -> str:
    return "shc:/" + "".join(f"{ord(ch) - 45:02d}" for ch in shc_jws())


def ccda() -> bytes:
    return b"""<?xml version="1.0"?>
<ClinicalDocument xmlns="urn:hl7-org:v3">
  <recordTarget><patientRole><patient><name><given>Jane</given><family>Doe</family></name><birthTime value="19800402"/></patient></patientRole></recordTarget>
  <component><structuredBody><component><section><title>Immunizations</title>
    <entry><substanceAdministration classCode="SBADM" moodCode="EVN" negationInd="false">
      <effectiveTime value="20240915"/>
      <routeCode code="C28161" displayName="Intramuscular"/>
      <approachSiteCode displayName="Right deltoid"/>
      <consumable><manufacturedProduct><manufacturedMaterial>
        <code code="216" codeSystem="2.16.840.1.113883.12.292" displayName="Pneumococcal conjugate PCV20"/>
        <lotNumberText>LM4410</lotNumberText></manufacturedMaterial>
        <manufacturerOrganization><name>Pfizer</name></manufacturerOrganization></manufacturedProduct></consumable>
      <performer><assignedEntity><assignedPerson><name><given>Amy</given><family>Ruiz</family><suffix>RN</suffix></name></assignedPerson>
        <representedOrganization><name>Desert Family Medicine</name></representedOrganization></assignedEntity></performer>
    </substanceAdministration></entry>
    <entry><substanceAdministration classCode="SBADM" moodCode="INT"><effectiveTime value="20270101"/>
      <consumable><manufacturedProduct><manufacturedMaterial><code code="115" codeSystem="2.16.840.1.113883.12.292"/></manufacturedMaterial></manufacturedProduct></consumable>
    </substanceAdministration></entry>
  </section></component></structuredBody></component>
</ClinicalDocument>"""


def hl7() -> bytes:
    return "\r".join([
        "MSH|^~\\&|AZ-ASIIS|AZDHS|MEDVAULT|HOME|20260101120000||RSP^K11^RSP_K11|123|P|2.5.1",
        "PID|1||12345^^^AZ^SR||DOE^JANE^^^^^L||19800402|F",
        "ORC|RE||9999",
        "RXA|0|1|20250310|20250310|303^RSV, recombinant, adjuvanted^CVX|0.5|mL^mL^UCUM||00^New^NIP001|^RUIZ^AMY|^^^DESERT FAMILY MEDICINE||||AB12C||SKB^GlaxoSmithKline^MVX||||CP|A",
        "RXR|C28161^Intramuscular^NCIT|RA^Right Arm^HL70163",
        "ORC|RE||9998",
        "RXA|0|1|20250310|20250310|998^No vaccine administered^CVX|999||||||||||||||NA",
    ]).encode()


def history_csv() -> bytes:
    return (
        "Vaccine,Date Given,Dose,Lot Number,Manufacturer,Site,Given By,Location,Next Due\n"
        "Hepatitis A (Havrix),2025-01-20,1,HA123,GSK,Left arm,Dr. Patel,Travel Clinic,2025-07-20\n"
        "Typhoid (Typhim Vi),2025-01-20,,TY88,Sanofi,Right arm,Dr. Patel,Travel Clinic,\n"
        "Yellow fever,01/20/2025,,YF001,Sanofi,Left arm,Dr. Patel,Travel Clinic,\n"
        ",,,,,,,,\n"
    ).encode()
