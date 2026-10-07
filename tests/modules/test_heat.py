from types import SimpleNamespace

from app.modules.runs.heat import summarise_heat


def _row(sensor: str, temperature: float, humidity: float):
    return SimpleNamespace(
        sensor_package_name=sensor,
        temperature=temperature,
        humidity=humidity,
    )


def test_summarise_heat_groups_each_airbeam():
    summary = summarise_heat(
        [
            _row("AirBeam3:AAA", 30, 60),
            _row("AirBeam3:AAA", 32, 62),
            _row("AirBeam3:BBB", 28, 70),
        ]
    )
    assert summary.has_data is True
    assert summary.readings_count == 3
    assert summary.sensor_count == 2
    assert summary.mean_temperature == 30.0
    assert [sensor.sensor_package_name for sensor in summary.sensors] == [
        "AirBeam3:AAA",
        "AirBeam3:BBB",
    ]
    assert summary.sensors[0].readings_count == 2
    assert summary.sensors[0].mean_temperature == 31.0


def test_summarise_heat_is_empty_without_rows():
    summary = summarise_heat([])
    assert summary.has_data is False
    assert summary.readings_count == 0
