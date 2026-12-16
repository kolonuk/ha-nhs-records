import pytest

from scripts.next_version import VersionError, next_version


@pytest.mark.parametrize("latest, requested, expected", [
    (None, "", "0.01"),            # first ever release
    ("v0.01", "", "0.02"),
    ("v0.09", "", "0.10"),         # two-digit minor, sorts correctly
    ("v0.98", "", "0.99"),
    ("v1.05", "", "1.06"),
    ("v0.07", "1.00", "1.00"),     # a manual major bump
    ("v0.07", "v1.00", "1.00"),    # a leading v is accepted
    (None, "0.05", "0.05"),
])
def test_next_version(latest, requested, expected):
    assert next_version(latest, requested) == expected


def test_minor_99_cannot_roll_over_automatically():
    with pytest.raises(VersionError, match="major"):
        next_version("v0.99", "")


@pytest.mark.parametrize("bad", ["1", "1.0", "1.001", "a.bc", "1.2.3", "01.00"])
def test_rejects_malformed_requested_version(bad):
    with pytest.raises(VersionError):
        next_version("v0.01", bad)


@pytest.mark.parametrize("requested", ["0.01", "0.02", "0.03"])
def test_refuses_a_version_that_is_not_newer(requested):
    with pytest.raises(VersionError, match="newer"):
        next_version("v0.03", requested)
