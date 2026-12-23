from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from nearby_pipeline import prefilter
from nearby_pipeline.collectors.sites import event_links, parse_jsonld_events
from nearby_pipeline.extract import completeness, normalize
from nearby_pipeline.models import ExtractedEvent, RawPost
from nearby_pipeline.processor import from_structured

TZ = ZoneInfo("Asia/Almaty")


def test_prefilter_accepts_announcement():
    assert prefilter.looks_like_event("Джазовый вечер в субботу в 19:30 на Арбате, вход свободный")


def test_prefilter_rejects_ads():
    assert not prefilter.looks_like_event("Купите новый iPhone со скидкой 15% по промокоду ALMATY!")


def test_prefilter_short_text_with_image_passes():
    assert prefilter.looks_like_event("Ждём вас!", has_image=True)


def test_normalize_bumps_year_for_january_in_december():
    published = datetime(2026, 12, 5, 12, 0, tzinfo=TZ)
    ev = ExtractedEvent(is_event=True, title="x", starts_at=datetime(2026, 1, 12, 19, 0, tzinfo=TZ))
    assert normalize(ev, published).starts_at.year == 2027


def test_normalize_event_without_time_is_not_event():
    ev = ExtractedEvent(is_event=True, title="x")
    assert normalize(ev, datetime.now(timezone.utc)).is_event is False


def test_completeness():
    full = ExtractedEvent(is_event=True, title="x", starts_at=datetime.now(TZ), place_text="Арбат",
                          category="concert", is_free=True, description="d")
    assert completeness(full) == 1.0


HTML = """
<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"MusicEvent","name":"Концерт",
 "startDate":"2026-12-12T19:00:00+05:00",
 "location":{"@type":"Place","name":"Дворец Республики","address":{"streetAddress":"пр. Достык 56"}},
 "offers":{"@type":"Offer","price":"8000","url":"https://example.kz/t/1"}}
</script></head>
<body><a href="/almaty/kontserty/koncert-1">1</a><a href="/almaty/article/news">n</a>
<a href="https://other.kz/almaty/a/b">x</a></body></html>
"""


def test_jsonld_parse_and_structured_conversion():
    evs = parse_jsonld_events(HTML)
    assert len(evs) == 1
    post = RawPost(platform="site", source_handle="example.kz", external_id="1",
                   published_at=datetime(2026, 12, 5, tzinfo=timezone.utc), structured=evs[0])
    ev = from_structured(post)
    assert ev.venue_name == "Дворец Республики"
    assert ev.street_address == "пр. Достык 56"
    assert ev.price_min == 8000
    assert ev.starts_at.hour == 19


def test_event_links_same_domain_only():
    links = event_links(HTML, "https://example.kz/almaty")
    assert links == ["https://example.kz/almaty/kontserty/koncert-1"]


def test_split_venue_and_normalize_address():
    from nearby_pipeline.geocode import normalize_address
    from nearby_pipeline.processor import split_venue

    assert split_venue("Harats pub, пр. Аль-Фараби, 7к5а") == ("Harats pub", "пр. Аль-Фараби, 7к5а")
    assert split_venue("ул. Абая, 10") == (None, "ул. Абая, 10")
    assert split_venue("Жамбыла, 133") == (None, "Жамбыла, 133")
    assert split_venue("HM Lounge Bar, Жамбыла, 133") == ("HM Lounge Bar", "Жамбыла, 133")
    assert normalize_address("ул. Сейфуллина, 24, Алматы") == "Сейфуллина 24"


def test_from_structured_drops_event_title_as_venue():
    from datetime import datetime, timezone

    from nearby_pipeline.models import RawPost
    from nearby_pipeline.processor import from_structured

    post = RawPost(platform="site", source_handle="sxodim.com", external_id="x", published_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                   structured={"name": "Стендап Анар", "startDate": "2026-12-05T19:00:00+05:00",
                               "location": {"name": "Стендап Анар", "address": {"streetAddress": "Нұрлы Тау, ул. Сейфуллина, 24"}}})
    ev = from_structured(post)
    assert ev.venue_name == "Нұрлы Тау"
    assert ev.street_address == "ул. Сейфуллина, 24"


def test_street_dictionary_ru_to_kk():
    from nearby_pipeline import streets

    elements = [
        {"tags": {"highway": "secondary", "name": "Достық даңғылы", "name:ru": "проспект Достык"}},
        {"tags": {"highway": "residential", "name": "улица Достык"}},
        {"tags": {"highway": "tertiary", "name": "Мұқан Төлебаев көшесі", "name:ru": "улица Мукана Тулебаева"}},
        {"tags": {"highway": "residential", "name": "Нұрлыбаев көшесі", "old_name:ru": "улица Панфилова"}},
        {"tags": {"highway": "tertiary", "name": "Панфилов көшесі", "name:ru": "улица Панфилова"}},
    ]
    m = streets.build(elements)
    streets.mapping.cache_clear()
    orig = streets.mapping
    streets.mapping = lambda: m
    try:
        assert streets.to_kazakh("пр. Достык")[0] == "Достық даңғылы"
        assert streets.to_kazakh("ул. Панфилова")[0] == "Панфилов көшесі"
        assert "Мұқан Төлебаев көшесі" in streets.to_kazakh("ул. Тулебаева")
    finally:
        streets.mapping = orig


def test_guess_category_from_breadcrumbs():
    from nearby_pipeline.models import Category
    from nearby_pipeline.processor import guess_category

    assert guess_category("Stand Up", "Стендап-концерт Анар") == Category.standup
    assert guess_category("Театр", "Лиара") == Category.theatre
    assert guess_category("", "Неизвестно что") == Category.other


def test_address_inside_location_name():
    """Афиша без streetAddress: адрес целиком в location.name."""
    from datetime import datetime, timezone

    from nearby_pipeline.models import RawPost
    from nearby_pipeline.processor import from_structured

    def parse(name):
        return from_structured(RawPost(
            platform="site", source_handle="sxodim.com", external_id="1", text="",
            published_at=datetime.now(timezone.utc),
            structured={"name": "Спектакль", "startDate": "2027-02-21T19:00:00+05:00",
                        "location": {"name": name, "address": {"addressLocality": "Алматы"}}}))

    ev = parse("Театр Concordia, \u200bул. Богенбай Батыра, 151")
    assert (ev.venue_name, ev.street_address) == ("Театр Concordia", "ул. Богенбай Батыра, 151")
    ev = parse("Дворец Республики")
    assert (ev.venue_name, ev.street_address) == ("Дворец Республики", None)
