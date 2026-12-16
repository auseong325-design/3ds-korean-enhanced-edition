"""microSD 관리에서 실제로 쓰는 일본판 HUD와 한국어 날짜의 호환성."""
from k3ee import bcfnt, darc, lz, msbt
from k3ee.build import find_extracted, module_meta
from k3ee.paths import ROOT


def test_weekdays_and_original_hud_glyphs(release_package):
    meta = module_meta(ROOT / "modules/mcopy")
    stock = find_extracted(meta["title_id"], meta["version"]) / "romfs"
    rom = release_package / "files/mcopy/romfs"
    old = bcfnt.parse((stock / "font/Hud_JP.bcfnt").read_bytes())
    new = bcfnt.parse((rom / "font/Hud_JP.bcfnt").read_bytes())
    kr = bcfnt.parse((rom / "font/Hud_KR.bcfnt").read_bytes())
    archive = darc.read_darc(lz.decompress((rom / "message_KR_LZ.bin").read_bytes()))
    labels = msbt.read_msbt(archive["message_hud/KR_Hangeul/hud.msbt"])
    days = "".join(labels["week_" + day] for day in "sun mon tue wed thu fri sat".split())
    assert days == "일월화수목금토" and labels["lau_date"] == "%M/%d(%w)"
    assert new.finf == old.finf and set(new.cmap) == set(old.cmap) | set(map(ord, days))
    for code, i in old.cmap.items():
        assert new.cmap[code] == i and new.widths[i] == old.widths[i] and new.glyph(i) == old.glyph(i)
    for code in map(ord, days):
        i, j = new.cmap[code], kr.cmap[code]
        assert new.widths[i] == kr.widths[j] and new.glyph(i)[:kr.tglp["cell_height"]] == kr.glyph(j)
        assert any(alpha for row in new.glyph(i) for _, alpha in row)
    for path in (rom / "font").glob("*.bcfnt"):
        assert set(map(ord, days + "0123456789()/ :")) <= bcfnt.parse(path.read_bytes()).cmap.keys()
    for module in ("olv", "nnid-settings"):
        path = release_package / "files" / module / "romfs/font/Hud.bcfnt"
        assert set(map(ord, days + "0123456789()/ :")) <= bcfnt.parse(path.read_bytes()).cmap.keys()
