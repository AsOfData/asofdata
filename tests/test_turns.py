"""The morning and the evening run share one archive, so only one may work at a time."""

import pytest

from openbb_vahan.turns import only_one


def test_a_second_run_waits_until_the_first_is_over(tmp_path, capsys):
    first = only_one(tmp_path)
    first.__enter__()
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            first.__exit__(None, None, None)

    with only_one(tmp_path, sleep):
        assert len(waits) == 3
    assert capsys.readouterr().out.count("Waiting") == 1


def test_it_does_not_wait_when_nothing_else_works(tmp_path):
    for _ in range(2):
        with only_one(tmp_path / "new folder", lambda seconds: pytest.fail("it waited")):
            pass


def test_a_run_that_crashed_does_not_block_the_next(tmp_path):
    with pytest.raises(OSError, match="disk full"), only_one(tmp_path):
        raise OSError("disk full")
    with only_one(tmp_path, lambda seconds: pytest.fail("it waited")):
        pass
