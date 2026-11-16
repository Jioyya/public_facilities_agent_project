"""教育分类判定单测（离线）。样本取自 OSM 试跑真实名称。"""
from synplan.dataio.coords import gcj02_to_wgs84, wgs84_to_gcj02
from synplan.dataio.edu_classify import classify_explicit, classify_name


def _l3(name):
    return classify_name(name)[0]


def test_kindergarten():
    assert _l3("华农幼儿园") == "幼儿园"
    assert _l3("武汉市常码头幼儿园") == "幼儿园"
    assert _l3("汉南小学幼儿园") == "幼儿园"  # 幼儿园优先于小学


def test_primary():
    assert _l3("江汉区大兴路小学") == "小学"
    assert _l3("武昌区三道街小学（民主路校区）") == "小学"
    assert _l3("汉口回民小学") == "小学"


def test_middle_school_variants():
    assert _l3("初级中学") == "初中"
    assert _l3("武汉十一崇仁初级中学") == "初中"
    assert _l3("武汉市第52中学") == "初中"      # 弱置信，待人工
    assert _l3("马房山中学") == "中学"


def test_nine_year_and_high():
    assert _l3("光谷实验中学附属学校") == "九年一贯制"
    assert _l3("武汉中学高中部") == "高中"


def test_non_basic_education():
    assert _l3("华中师范大学化学学院") == "edu_other"
    assert _l3("警官职业学院") == "edu_other"
    assert _l3("新华电脑学校") == "edu_other"
    assert _l3("武昌区教师进修学校") == "edu_other"


def test_unknown_manual_list():
    assert _l3("枫叶寄宿学校") == "unknown"
    assert _l3("安陆市涢东学校") == "unknown"
    assert _l3("") == "unknown"


def test_explicit_category_priority():
    l3, l2, method, conf = classify_explicit("小学", "无名点")
    assert (l3, l2, method) == ("小学", "小学", "explicit")
    # 显式字段不可识别 → 退回名称推断
    l3, _, method, _ = classify_explicit("其他", "新华电脑学校")
    assert l3 == "edu_other" and method == "name_infer"


def test_gcj02_roundtrip():
    # 武汉市中心附近往返偏差应在 1e-4 度（≈10m）内
    lon, lat = 114.305, 30.593
    g_lon, g_lat = wgs84_to_gcj02(lon, lat)
    assert abs(g_lon - lon) > 1e-5  # 偏移确实发生
    back_lon, back_lat = gcj02_to_wgs84(g_lon, g_lat)
    assert abs(back_lon - lon) < 1e-4
    assert abs(back_lat - lat) < 1e-4
