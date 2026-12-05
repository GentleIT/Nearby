from datetime import datetime, timedelta, timezone

from nearby_pipeline import bursts, credibility as cred, similarity
from nearby_pipeline.geocode import Candidate, combine, haversine_m
from nearby_pipeline.ulid import new_ulid, ulid_time_ms


def test_credibility_independent_sources_add_up():
    one = cred.credibility([cred.Evidence("telegram:a", 0.6, 1.0)])
    two = cred.credibility([cred.Evidence("telegram:a", 0.6, 1.0), cred.Evidence("telegram:b", 0.6, 1.0)])
    assert one == 0.6
    assert abs(two - 0.84) < 1e-9


def test_credibility_forwards_count_once():
    fwd = [cred.Evidence(cred.origin_of("telegram", h, "src"), 0.6, 1.0) for h in ("a", "b", "c")]
    assert cred.credibility(fwd) == 0.6


def test_site_confirmation_dominates():
    v = cred.credibility([cred.Evidence("telegram:a", 0.4, 0.5), cred.Evidence("site:sxodim.com", cred.SITE_REPUTATION, 1.0)])
    assert v > 0.98


def test_reputation_smoothing():
    assert cred.updated_reputation(0, 0) == 0.5
    assert 0.5 < cred.updated_reputation(8, 10) < 0.8


def test_similarity_same_event_merges():
    t = datetime(2026, 12, 12, 19, 30, tzinfo=timezone.utc)
    s = similarity.score(0.9, 40, t, t)
    assert similarity.decision(s.total) == "merge"


def test_similarity_different_place_and_time_is_new():
    t = datetime(2026, 12, 12, 19, 30, tzinfo=timezone.utc)
    s = similarity.score(0.3, 3000, t, t + timedelta(hours=3))
    assert similarity.decision(s.total) == "new"


def test_similarity_gray_zone():
    t = datetime(2026, 12, 12, 19, 30, tzinfo=timezone.utc)
    s = similarity.score(0.65, 150, t, t + timedelta(minutes=30))  # 0.325+0.152+0.195 = 0.67
    assert similarity.decision(s.total) == "judge"


def test_union_find():
    uf = similarity.UnionFind(5)
    uf.union(0, 1)
    uf.union(3, 4)
    uf.union(1, 4)
    assert sorted(len(g) for g in uf.groups()) == [1, 4]


def test_geocode_agreement_raises_confidence():
    venue = Candidate(43.2618, 76.9435, "gazetteer_venue", 1.0)
    near = Candidate(43.2620, 76.9437, "nominatim_landmark", 0.8)
    far = Candidate(43.2210, 76.9117, "nominatim_landmark", 0.8)
    agree = combine([venue, near])
    disagree = combine([venue, far])
    assert agree.method == "gazetteer_venue"
    assert agree.confidence > disagree.confidence
    # несогласный кандидат снижает уверенность, но не растягивает круг на километры
    assert disagree.radius_m < 200
    assert (disagree.lat, disagree.lon) == (venue.lat, venue.lon)


def test_geocode_heavier_cluster_wins():
    # два согласных источника против одного более точного, но одинокого
    lone = Candidate(43.2524, 76.9456, "photon_venue", 1.0)        # филиал сети в другом районе
    addr = Candidate(43.2300, 76.9460, "photon_address", 1.0)
    lm = Candidate(43.2302, 76.9462, "gazetteer_landmark", 0.9)
    r = combine([lone, addr, lm])
    assert abs(r.lat - 43.2300) < 1e-3
    assert r.method == "photon_address"


def test_geocode_outside_almaty_rejected():
    assert combine([Candidate(51.16, 71.47, "nominatim_address", 1.0)]) is None


def test_haversine():
    # Арбат -> площадь Республики ≈ 2.6 км
    d = haversine_m(43.2618, 76.9435, 43.2383, 76.9455)
    assert 2500 < d < 2800


def test_burst_zscore():
    lam = bursts.expected([1, 0, 2, 1], city_share=0.5)
    assert bursts.z_score(10, lam) > bursts.Z_THRESHOLD
    assert bursts.z_score(1, lam) < bursts.Z_THRESHOLD


def test_ulid_sortable():
    a, b = new_ulid(1_700_000_000_000), new_ulid(1_700_000_000_001)
    assert len(a) == 26 and a < b
    assert ulid_time_ms(a) == 1_700_000_000_000


def test_cosine_accepts_pgvector():
    import numpy as np
    from pgvector import Vector

    from nearby_pipeline.embed import cosine

    v = np.array([1.0, 0.0, 1.0], dtype=np.float32)
    assert abs(cosine(v, Vector([1.0, 0.0, 1.0])) - 1.0) < 1e-6
