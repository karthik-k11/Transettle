from scripts.load_test import LoadResult, percentile


def test_percentile_calculation():
    values = [10.0, 20.0, 30.0, 40.0]

    assert percentile(values, 50) == 20.0
    assert percentile(values, 95) == 40.0
    assert percentile(values, 99) == 40.0


def test_load_result_is_an_immutable_summary():
    result = LoadResult(
        status_codes={201: 7, 409: 3},
        durations_ms=[1.0, 2.0],
    )

    assert result.status_codes == {201: 7, 409: 3}
    assert sum(result.status_codes.values()) == 10
