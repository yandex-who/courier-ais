from common.geo import fallback_eta_minutes, haversine_km


def test_spb_moscow_distance():
    assert 620 < haversine_km(59.9343, 30.3351, 55.7558, 37.6173) < 650


def test_zero_distance():
    assert haversine_km(60.0, 30.0, 60.0, 30.0) == 0


def test_fallback_eta_min_one_minute():
    assert fallback_eta_minutes(0.0) == 1
