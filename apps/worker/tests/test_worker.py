from repopilot_worker.main import get_worker_info


def test_worker_info() -> None:
    info = get_worker_info()
    assert info["service"] == "repopilot-worker"
