"""Fictional dental records in the formats offices export (no real data)."""
import io
import json
import zipfile


def _pdf(lines: list[tuple[float, float, str, int]]) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=letter)
    for x, y, text, size in lines:
        c.setFont("Helvetica-Bold" if size > 11 else "Helvetica", size)
        c.drawString(x, y, text)
    c.save()
    return b.getvalue()


def history_pdf() -> bytes:
    """A treatment history / ledger as practice-management software prints it."""
    rows = [
        ("03/14/2025", "D0120", "Periodic oral evaluation", "", "", "$65.00"),
        ("03/14/2025", "D1110", "Prophylaxis - adult", "", "", "$120.00"),
        ("03/14/2025", "D0274", "Bitewings - four radiographic images", "", "", "$78.00"),
        ("04/02/2025", "D2392", "Resin-based composite - two surfaces, posterior", "14", "MO", "$215.00"),
        ("04/02/2025", "D2391", "Resin-based composite - one surface, posterior", "19", "O", "$170.00"),
        ("09/18/2025", "D2740", "Crown - porcelain/ceramic", "30", "", "$1,250.00"),
        ("09/18/2025", "D2950", "Core buildup, including any pins", "30", "", "$310.00"),
        ("11/20/2025", "D3330", "Endodontic therapy, molar tooth", "3", "", "$1,100.00"),
    ]
    lines = [
        (50, 750, "Sunrise Family Dental", 16),
        (50, 732, "1200 E Camelback Rd, Phoenix, AZ 85014   (602) 555-0142", 9),
        (50, 720, "Maria Lopez, DDS      NPI 1234567890", 9),
        (50, 690, "Patient Treatment History", 13),
        (50, 672, "Patient: DOE, JANE      DOB: 04/02/1980      Account: 10442", 9),
        (50, 645, "Date", 9), (120, 645, "Code", 9), (170, 645, "Description", 9), (420, 645, "Tooth", 9), (460, 645, "Surf", 9), (510, 645, "Fee", 9),
    ]
    y = 628
    for d, code, desc, tooth, surf, fee in rows:
        lines += [(50, y, d, 9), (120, y, code, 9), (170, y, desc, 9), (420, y, tooth, 9), (460, y, surf, 9), (510, y, fee, 9)]
        y -= 16
    y -= 20
    lines += [(50, y, "Treatment Plan", 13)]
    y -= 18
    lines += [(50, y, "D2750", 9), (120, y, "Crown - porcelain fused to high noble metal", 9), (420, y, "#18", 9), (510, y, "$1,180.00", 9)]
    return _pdf(lines)


def invoice_pdf() -> bytes:
    lines = [
        (50, 750, "Sunrise Family Dental", 16),
        (50, 732, "1200 E Camelback Rd, Phoenix, AZ 85014   (602) 555-0142", 9),
        (50, 705, "STATEMENT", 13),
        (50, 690, "Statement #: ST-88213", 9), (300, 690, "Statement Date: 09/18/2025", 9),
        (50, 676, "Patient: DOE, JANE", 9),
        (50, 650, "Date", 9), (120, 650, "Code", 9), (170, 650, "Description", 9), (400, 650, "Tooth", 9), (510, 650, "Charge", 9),
        (50, 634, "09/18/2025", 9), (120, 634, "D2740", 9), (170, 634, "Crown - porcelain/ceramic", 9), (400, 634, "30", 9), (510, 634, "$1,250.00", 9),
        (50, 618, "09/18/2025", 9), (120, 618, "D2950", 9), (170, 618, "Core buildup", 9), (400, 618, "30", 9), (510, 618, "$310.00", 9),
        (350, 580, "Total Charges", 9), (510, 580, "$1,560.00", 9),
        (350, 566, "Insurance Payment", 9), (510, 566, "($780.00)", 9),
        (350, 552, "Adjustments", 9), (510, 552, "($120.00)", 9),
        (350, 538, "Patient Payment", 9), (510, 538, "($200.00)", 9),
        (350, 524, "Balance Due", 9), (510, 524, "$460.00", 9),
    ]
    return _pdf(lines)


def history_csv() -> bytes:
    return (
        "Date,Proc Code,Description,Tooth,Surface,Fee,Provider,Status\r\n"
        "01/09/2024,D0150,Comprehensive exam,,,95.00,Dr. Maria Lopez,Complete\r\n"
        "01/09/2024,D0210,Full mouth x-rays,,,140.00,Dr. Maria Lopez,Complete\r\n"
        "02/15/2024,D2161,Amalgam 4+ surfaces,#2,MODL,205.00,Dr. Maria Lopez,Complete\r\n"
        "02/15/2024,D1351,Sealant,15,O,48.00,Dr. Maria Lopez,Complete\r\n"
        ",D6010,Implant body,19,,2400.00,Dr. Maria Lopez,Treatment Plan\r\n"
    ).encode()


def fhir_bundle() -> bytes:
    b = {
        "resourceType": "Bundle", "type": "collection",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"family": "Doe", "given": ["Jane"]}], "birthDate": "1980-04-02"}},
            {"resource": {"resourceType": "Practitioner", "id": "dr1", "name": [{"prefix": ["Dr."], "given": ["Alan"], "family": "Chen", "suffix": ["DMD"]}],
                          "telecom": [{"system": "phone", "value": "480-555-0199"}], "identifier": [{"system": "http://hl7.org/fhir/sid/us-npi", "value": "9876543210"}]}},
            {"resource": {"resourceType": "Organization", "id": "o1", "name": "Desert Endodontics"}},
            {"resource": {"resourceType": "Encounter", "id": "e1", "status": "finished", "period": {"start": "2026-01-12T09:00:00-07:00"},
                          "type": [{"text": "Root canal consult"}], "participant": [{"individual": {"reference": "Practitioner/dr1"}}]}},
            {"resource": {"resourceType": "Procedure", "id": "pr1", "status": "completed", "performedDateTime": "2026-01-12",
                          "code": {"coding": [{"system": "http://www.ada.org/cdt", "code": "D3320", "display": "Endodontic therapy, premolar"}]},
                          "bodySite": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/ex-tooth", "code": "24"}]}],
                          "performer": [{"actor": {"reference": "Practitioner/dr1"}}]}},
            {"resource": {"resourceType": "ExplanationOfBenefit", "id": "eob1", "created": "2026-01-20",
                          "item": [{"sequence": 1, "productOrService": {"coding": [{"system": "http://www.ada.org/cdt", "code": "D3320"}]},
                                    "servicedDate": "2026-01-12", "bodySite": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/ex-tooth", "code": "24"}]},
                                    "net": {"value": 950.0, "currency": "USD"},
                                    "adjudication": [{"category": {"coding": [{"code": "benefit"}]}, "amount": {"value": 475.0}}]}]}},
        ],
    }
    return json.dumps(b).encode()


def ccda() -> bytes:
    return b"""<?xml version="1.0" encoding="UTF-8"?>
<ClinicalDocument xmlns="urn:hl7-org:v3">
  <recordTarget><patientRole><patient><name><given>Jane</given><family>Doe</family></name><birthTime value="19800402"/></patient></patientRole></recordTarget>
  <component><structuredBody><component><section>
    <title>Procedures</title>
    <entry><procedure classCode="PROC" moodCode="EVN">
      <code code="D7140" codeSystem="2.16.840.1.113883.6.13" displayName="Extraction, erupted tooth"/>
      <statusCode code="completed"/>
      <effectiveTime value="20250610"/>
      <targetSiteCode code="1" displayName="Tooth 1"/>
      <performer><assignedEntity><telecom value="tel:+1-602-555-0142"/>
        <assignedPerson><name><given>Maria</given><family>Lopez</family><suffix>DDS</suffix></name></assignedPerson>
        <representedOrganization><name>Sunrise Family Dental</name></representedOrganization></assignedEntity></performer>
    </procedure></entry>
    <entry><procedure classCode="PROC" moodCode="INT">
      <code code="D9944" codeSystem="2.16.840.1.113883.6.13" displayName="Occlusal guard"/>
      <effectiveTime value="20260301"/>
    </procedure></entry>
  </section></component></structuredBody></component>
</ClinicalDocument>"""


def xray_jpeg(shade: int = 0) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("L", (320, 240), 20)
    d = ImageDraw.Draw(im)
    for i in range(4):
        d.rounded_rectangle((30 + i * 70, 40, 90 + i * 70, 200), 18, fill=200 - i * 10 - shade)
    b = io.BytesIO()
    im.save(b, "JPEG")
    return b.getvalue()


def export_zip() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Export/history.csv", history_csv())
        z.writestr("Export/TreatmentHistory.pdf", history_pdf())
        z.writestr("Export/Images/BW_2025-03-14_1.jpg", xray_jpeg())
        z.writestr("Export/Images/BW_2025-03-14_2.jpg", xray_jpeg(40))
        z.writestr("Export/Viewer/viewer.exe", b"MZ junk")
        z.writestr("__MACOSX/._history.csv", b"junk")
    return b.getvalue()
