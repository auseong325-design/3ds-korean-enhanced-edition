"""닌텐도 애니메이션 채널(유럽판 0004000000141200 v16) 보류 판정의 근거 고정(docs/ANIME_CHANNEL.md).

소유자 CIA를 풀어 둔 것이 없으면 건너뛴다.
"""
import json
import re
import struct

import pytest

from k3ee.paths import EXTRACTED

ROOT = EXTRACTED / "eur" / "0004000000141200_v16"
RES = ROOT / "romfs" / "bootapp" / "resources"
SCRIPTS = RES / "scripts"
pytestmark = pytest.mark.skipif(not (SCRIPTS / "lightningplayer.lua").exists(), reason="애니메이션 채널 원본을 풀어 두지 않음")


def _lua(name):
    return (SCRIPTS / name).read_text(encoding="utf-8")


def test_version_and_no_video_in_the_app():
    info = json.loads((ROOT / "info.json").read_text(encoding="utf-8"))
    assert info["title_id"] == "0004000000141200" and info["title_version"] == 16
    assert info["source_sha256"] == "e246dbc39ee9b41d592f2126e6afdf641c6749852f84bc4739a0e9ad81f38ec3"
    files = [p for p in (ROOT / "romfs").rglob("*") if p.is_file()] + [ROOT / "content1" / "romfs" / "Manual.bcma"]
    assert not [p for p in files if p.suffix == ".moflex" or b"L2\xaa\xab" in p.read_bytes()]
    assert not (ROOT / "romfs" / "data").exists()


def test_debug_catalog_is_off_and_points_only_to_remote_media():
    handler, debug = _lua("content/cataloghandler.lua"), _lua("content/debugcatalog.lua")
    assert re.search(r"^useDebugCatalog = false", handler, re.M)
    assert 'self.serviceUrl = self.serviceUrl4' in handler and "https://front-lightning.nintendo.eu/front/service" in handler
    media = re.findall(r'"(\w+://[^"]+\.(?:moflex|3dst))"', debug)
    assert len(media) == 82 and all(m.startswith("https://") for m in media)
    assert set(re.findall(r'"(rom:/[^"]+)"', debug)) == {"rom:/data/age-preroll-video/GB-6.moflex"}   # RomFS에 없는 파일


def test_offline_start_only_repeats_the_no_network_message():
    player = _lua("lightningplayer.lua")
    assert re.search(r'while not self:connectingToNetworkFlow\(\) do\s+self:notifyUser\(__\("MSG_NO_NETWORK"\)', player)
    assert "if not ReedPlayer_isNetworkAvailable() then" in player
    assert "MSG_NNID_REQUIRED" in _lua("content/cataloghandler.lua")
    saves = re.findall(r"self\.saveFilename = '([^']+)'", "".join(p.read_text(encoding="utf-8") for p in SCRIPTS.rglob("*.lua")))
    assert sorted(saves) == ["PCPinCode.txt", "currentlyPlaying.txt"]           # 이어 보기 위치·보호자 PIN뿐
    config = json.loads((ROOT / "romfs" / "bootapp" / "config.json").read_text(encoding="utf-8"))
    assert config["extSaveDataId"] == 5138 and config["useSDCard"] is False


def test_korean_falls_back_to_english_and_fonts_have_no_hangul():
    strings = RES / "strings"
    assert sorted(p.name for p in strings.iterdir() if p.is_dir()) == ["eur_de", "eur_en", "eur_es", "eur_fr", "eur_it", "eur_nl", "eur_pt", "eur_ru"]
    assert (strings / "strings.json").read_bytes() == (strings / "eur_en" / "strings.json").read_bytes()
    for name in ("nintendo_14.fnt", "nintendo_18.fnt"):
        data = (RES / "fonts" / name).read_bytes()
        assert data[:4] == b"BMF\x03"
        pos, chars = 4, []
        while pos < len(data):
            kind, size = data[pos], struct.unpack_from("<I", data, pos + 1)[0]
            if kind == 4:
                chars = [struct.unpack_from("<I", data, pos + 5 + i * 20)[0] for i in range(size // 20)]
            pos += 5 + size
        assert chars and not [c for c in chars if 0xAC00 <= c <= 0xD7A3]
    icon = (ROOT / "exefs" / "icon.bin").read_bytes()
    assert struct.unpack_from("<I", icon, 0x2018)[0] == 0xC                     # 유럽·호주
    assert icon[8 + 7 * 0x200:8 + 7 * 0x200 + 0x80].strip(b"\0") == b""
