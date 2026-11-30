"""What a host must be able to prove about itself, without someone reading its files (#502).

Issue #502 closes only when a host can show, from its own `/status`, that it is text-only, which machine it is,
and that its records are attributable. That evidence is only worth quoting if the fields mean what they say, so
these tests pin `status_payload` and the machine stamp.
"""

from __future__ import annotations

from types import SimpleNamespace

from laclaugpt_data_collection.capture_server import status_payload
from laclaugpt_data_collection.distributed_capture import stamp_machine

_UNSET = object()


def server(
    *, objects=None, bucket: str = "", machine: str = "custom", mirror=_UNSET
) -> SimpleNamespace:
    sink = SimpleNamespace(objects=objects, settings=SimpleNamespace(s3_bucket=bucket))
    return SimpleNamespace(
        machine=machine,
        run_id="20261130T000000Z",
        cfg=SimpleNamespace(study="ai26"),
        active=lambda: True,
        local_today=lambda: "2026-11-30",
        stats={"captures": 0},
        store=SimpleNamespace(seen_count=lambda: 0),
        capture_media_inline=False,
        capture_media_max_bytes=64 * 1024 * 1024,
        mirror=SimpleNamespace(sink=sink, synced_total=0, rejected_total=0, last_error="")
        if mirror is _UNSET
        else mirror,
    )


class TestStatus:
    def test_a_text_only_host_says_the_object_store_is_disabled_and_names_no_bucket(self):
        payload = status_payload(server(objects=None, bucket="allas-not-used"))

        assert payload["object_store"] == "disabled"
        assert payload["s3_bucket"] == ""

    def test_a_host_that_really_has_a_store_says_so_and_names_it(self):
        payload = status_payload(server(objects=object(), bucket="a-bucket"))

        assert payload["object_store"] == "configured"
        assert payload["s3_bucket"] == "a-bucket"

    def test_the_host_can_be_identified_from_its_own_status(self):
        assert status_payload(server(machine="custom"))["machine"] == "custom"

    def test_a_local_only_profile_is_reported_as_such_not_as_healthy_distribution(self):
        payload = status_payload(server(mirror=None))

        assert payload["distributed"]["enabled"] is False


class TestMachineStamp:
    def test_the_running_label_wins_and_the_earlier_one_stays_visible(self):
        metadata = {"machine": "laptop"}

        stamp_machine(metadata, "custom")

        assert metadata["machine"] == "custom"
        assert metadata["machine_reported"] == "laptop"

    def test_a_first_capture_is_stamped_without_inventing_an_earlier_label(self):
        metadata: dict[str, str] = {}

        stamp_machine(metadata, "custom")

        assert metadata == {"machine": "custom"}
        assert "machine_reported" not in metadata

    def test_agreeing_labels_do_not_create_a_discrepancy(self):
        metadata = {"machine": "custom"}

        stamp_machine(metadata, "custom")

        assert metadata == {"machine": "custom"}


def test_cron_installer_does_not_schedule_media():
    from pathlib import Path

    installer = Path("scripts/install_cron_ai26.sh").read_text()
    assert "run_ai26_localhost_collect.sh" in installer
    assert "run_ai26_localhost_sync.sh" in installer
    assert "run_ai26_localhost_media.sh" not in installer
