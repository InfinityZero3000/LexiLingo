"""Offline fixtures for admin Common Cartridge and QTI uploads."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.services.open_courses.cartridge import parse_cartridge

QTI = b"""<questestinterop xmlns="http://www.imsglobal.org/xsd/ims_qtiasiv1p2">
<assessment title="Verbs"><section title="Past"><item ident="1">
<presentation><material><mattext texttype="text/html">&lt;b&gt;Yesterday I ...&lt;/b&gt;</mattext></material>
<response_lid ident="r" rcardinality="Single"><render_choice>
<response_label ident="a"><material><mattext>walk</mattext></material></response_label>
<response_label ident="b"><material><mattext>walked</mattext></material></response_label>
</render_choice></response_lid></presentation>
<resprocessing><outcomes><decvar varname="SCORE"/></outcomes>
<respcondition><conditionvar><varequal respident="r">b</varequal></conditionvar>
<setvar action="Set" varname="SCORE">100</setvar></respcondition>
<respcondition><conditionvar><other/></conditionvar><setvar>0</setvar></respcondition>
</resprocessing></item></section></assessment></questestinterop>"""

MANIFEST = """<manifest xmlns="http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1">
<organizations><organization><item><item><title>Travel</title>
<item identifierref="reading"><title>Story</title></item>
<item identifierref="quiz"><title>Test</title></item></item></item></organization></organizations>
<resources>
<resource identifier="quiz" type="imsqti_xmlv1p2/imscc_xmlv1p1/assessment"><file href="q.xml"/></resource>
<resource identifier="reading" type="webcontent" href="pages/index.html"/>
</resources></manifest>"""


def package(manifest=MANIFEST, html="<p>Read me.</p>", qti=QTI):
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        archive.writestr("imsmanifest.xml", manifest)
        archive.writestr("pages/index.html", html)
        archive.writestr("q.xml", qti)
    return buf.getvalue()


def test_qti_uses_answer_text():
    assert parse_cartridge(QTI, xml_only=True) == [
        dict(
            unit="Verbs",
            lesson="Past",
            question="Yesterday I ...",
            options=["walk", "walked"],
            answer="walked",
            reading="",
            explanation="",
        )
    ]


def test_manifest_order_and_text_only():
    story, quiz = parse_cartridge(
        package(
            html='<style>hidden</style><p onclick="hidden">Read &amp; learn</p><script>hidden</script>'
        )
    )
    assert story["unit"] == quiz["unit"] == "Travel"
    assert story["lesson"] == "Story" and story["reading"] == "Read & learn"
    assert story["question"] == story["answer"] == ""
    assert quiz["lesson"] == "Test" and quiz["answer"] == "walked"


@pytest.mark.parametrize(
    "old,new",
    [
        (b"Single", b"Multiple"),
        (b"100", b"50"),
        (b"100", b"0"),
        (b"Set", b"Add"),
        (b">b</varequal>", b">x</varequal>"),
        (b'respident="r"', b'respident="s"'),
        (b"<other/>", b'<varequal respident="r">b</varequal>'),
        (b"<setvar>0", b"<setvar>1"),
        (b"walked", b"walk"),
        (b"response_lid", b"response_str"),
        (b"walked", b"x" * 301),
    ],
)
def test_ungradable_assessment_rejects_entire_package(old, new):
    with pytest.raises(ValueError):
        parse_cartridge(package(qti=QTI.replace(old, new)))


@pytest.mark.parametrize(
    "data",
    [
        b"not a zip",
        package(manifest=MANIFEST.replace("pages/", "../")),
        package(manifest=MANIFEST.replace("webcontent", "imsblti_xmlv1p0")),
        package(manifest=MANIFEST.replace("q.xml", "https://example.invalid/q.xml")),
        package(manifest="<!DOCTYPE manifest><manifest/>"),
        package(qti=b'<!DOCTYPE root [<!ENTITY a "X">]>' + QTI),
        package(html="<iframe></iframe>"),
        package(html="a" * 25001),
        package(html="a" * 2_000_001),
    ],
)
def test_invalid_archives(data):
    with pytest.raises(ValueError):
        parse_cartridge(data)


def test_limit_choice_count():
    extra = b"".join(
        f'<response_label ident="{key}"><material><mattext>{key}</mattext></material></response_label>'.encode()
        for key in "cdefg"
    )
    with pytest.raises(ValueError):
        parse_cartridge(
            QTI.replace(b"</render_choice>", extra + b"</render_choice>"), xml_only=True
        )


def test_score_must_match_declared_maximum():
    with pytest.raises(ValueError):
        parse_cartridge(
            QTI.replace(b"<decvar ", b'<decvar maxvalue="200" '), xml_only=True
        )
