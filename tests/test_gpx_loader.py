import pytest

from openrolle.adapters.gpx_loader import GpxError, load_gpx, parse_gpx
from openrolle.core.models import TrackPoint

GPX_11 = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Hausrunde</name>
    <trkseg>
      <trkpt lat="48.0" lon="8.0"><ele>100.0</ele></trkpt>
      <trkpt lat="48.001" lon="8.0"><ele>101.5</ele></trkpt>
    </trkseg>
    <trkseg>
      <trkpt lat="48.002" lon="8.0"><ele>103</ele></trkpt>
    </trkseg>
  </trk>
</gpx>
"""

GPX_10_ROUTE = """<?xml version="1.0"?>
<gpx version="1.0" xmlns="http://www.topografix.com/GPX/1/0">
  <rte><name>Geplant</name>
    <rtept lat="48.0" lon="8.0"/>
    <rtept lat="48.001" lon="8.001"><ele>12</ele></rtept>
  </rte>
</gpx>
"""


def test_parses_track_points_across_segments():
    name, points = parse_gpx(GPX_11)
    assert name == "Hausrunde"
    assert points == [
        TrackPoint(48.0, 8.0, 100.0),
        TrackPoint(48.001, 8.0, 101.5),
        TrackPoint(48.002, 8.0, 103.0),
    ]


def test_falls_back_to_route_points_and_missing_elevation():
    name, points = parse_gpx(GPX_10_ROUTE)
    assert name == "Geplant"
    assert points == [TrackPoint(48.0, 8.0, None), TrackPoint(48.001, 8.001, 12.0)]


def test_load_gpx_builds_route_from_file(tmp_path):
    path = tmp_path / "runde.gpx"
    path.write_text(GPX_11, encoding="utf-8")
    route = load_gpx(path)
    assert route.name == "Hausrunde"
    assert route.length_m == pytest.approx(2 * 111.195, rel=1e-3)


def test_name_defaults_to_file_name(tmp_path):
    path = tmp_path / "abendrunde.gpx"
    path.write_text(GPX_11.replace("<name>Hausrunde</name>", ""), encoding="utf-8")
    assert load_gpx(path).name == "abendrunde"


def test_bundled_demo_gpx_loads():
    route = load_gpx()
    assert 4_000 <= route.length_m <= 6_000
    assert route.track()


@pytest.mark.parametrize(
    "text",
    ["not xml at all", "<gpx xmlns='http://www.topografix.com/GPX/1/1'></gpx>",
     "<gpx><trk><trkseg><trkpt lat='x' lon='8'/></trkseg></trk></gpx>"],
)
def test_rejects_broken_or_empty_files(text):
    with pytest.raises(GpxError):
        parse_gpx(text)
