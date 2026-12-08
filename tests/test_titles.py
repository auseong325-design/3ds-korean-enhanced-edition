from k3ee.titles import find, load_catalog, region_of


def test_catalog_is_consistent():
    catalog = load_catalog()
    ids = [t["id"] for t in catalog["titles"]]
    assert len(ids) == len(set(ids)), "중복 타이틀 ID"
    for entry in catalog["titles"]:
        assert len(entry["id"]) == 16 and int(entry["id"], 16) >= 0
        regions = {"kor", "jpn", "usa", "eur", "common"}
        if entry["kind"] == "homebrew":
            regions.add("other")
        assert entry["region"] in regions


def test_lookup():
    assert region_of("000400300000a902") == "kor"
    assert region_of("0004013000003802") == "common"
    assert region_of("0004000000000000") == "other"
    assert find("000400100002BF00")["missing_in_kor"] is True
