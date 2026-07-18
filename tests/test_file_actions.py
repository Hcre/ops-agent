import pytest
from rollback.actions import CreateFile, DeleteFile, ReplaceFile, validate_relative_path

FP = "fp-v1:sha256:" + "a" * 64


def test_valid_actions_are_frozen():
    assert (
        CreateFile("root", "etc/app.conf", True, "draft", 0o640).relative_path
        == "etc/app.conf"
    )
    assert ReplaceFile("root", "etc/app.conf", FP, "draft").preserve_metadata
    assert DeleteFile("root", "etc/app.conf", FP).expected_fingerprint == FP


@pytest.mark.parametrize(
    "path", ["", "/etc/a", "a/", "a//b", "a/./b", "a/../b", "a\\b", "e\u0301"]
)
def test_invalid_paths(path):
    with pytest.raises((ValueError, TypeError)):
        validate_relative_path(path)


@pytest.mark.parametrize("mode", [True, -1, 0o1000, 0o10000])
def test_invalid_modes(mode):
    with pytest.raises(ValueError):
        CreateFile("root", "a", True, "draft", mode)
