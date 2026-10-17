"""Provider-specific parsers reject bindings from the other adapter."""
import pytest

from dramamuse import host_cloudinary, host_s3
from dramamuse.hospedagem import HostedMedia


@pytest.mark.parametrize("provider", [host_s3, host_cloudinary])
def test_adapters_share_binding_type(provider):
    assert provider.HostedMedia is HostedMedia


def test_adapter_parsers_reject_other_provider():
    sha = "a" * 64
    cloud = HostedMedia(sha, host_cloudinary._canonical("cloud", "video", 42),
                        "https://res.cloudinary.com/cloud/video/upload/v42/video.mp4")
    version = host_s3._Version("example-bucket", "us-east-1", "video.mp4", "version")
    s3 = HostedMedia(sha, version.binding, version.url)
    for adapter, accepted, rejected in ((host_s3, s3, cloud), (host_cloudinary, cloud, s3)):
        assert adapter.parse_binding(vars(accepted)) == accepted
        with pytest.raises(RuntimeError, match="binding"):
            adapter.parse_binding(vars(rejected))
