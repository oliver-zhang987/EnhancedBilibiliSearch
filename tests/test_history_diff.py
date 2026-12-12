from ebsearch.history_diff import compare_reports


def record(*claims):
    return {"topic": "灯箱", "report": {"disagreements": claims,
            "sources": [{"bvid": "BVA"}, {"bvid": "BVB"}]}}


def test_unrelated_missing_ambiguous_or_different_sources_are_not_paired():
    old = record("默认开启渐暗[1]", "保留手动校色[1]")
    for new in [record("默认不开启渐暗[1]", "不保留手动校色[1]"),
                record("旋钮在背面[1]", "保留手动校色[1]")]:
        assert not compare_reports(old, new)["changes"]
    for mark in ["", "[0]", "[2]", "[3]", "[1][99]"]:
        assert not compare_reports(record("默认开启渐暗[1]"), record("默认不开启渐暗" + mark))["changes"]
    change, = compare_reports(old, record("保留手动校色[1]", "默认不开启渐暗[1]"))["changes"]
    assert change["section"] == "disagreements" and change["before"]["text"] == "默认开启渐暗[1]"


def test_same_unicode_lowercase_and_spaces_as_history_selector():
    import pytest

    old = dict(record(), topic="Straße 灯箱")
    assert not compare_reports(old, dict(record(), topic=" STRAẞE\u0085灯箱 "))["changes"]
    with pytest.raises(ValueError, match="同一主题"):
        compare_reports(old, dict(record(), topic="STRASSE 灯箱"))
