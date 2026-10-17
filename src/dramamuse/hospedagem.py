"""Immutable media binding shared by the hosting adapters."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re


@dataclass(frozen=True)
class HostedMedia:
    video_sha256: str
    resource_version: str
    url: str

    def __post_init__(self):
        from .host_cloudinary import _parse_version as cloudinary_version
        from .host_s3 import _parse_version as s3_version

        provider = "S3"
        try:
            binding = json.loads(self.resource_version)
            if isinstance(binding, dict) and "cloudinary_version" in binding:
                provider = "Cloudinary"
            if not isinstance(self.video_sha256, str) or not re.fullmatch('[0-9a-f]{64}', self.video_sha256):
                raise ValueError()
            if provider == "S3":
                if s3_version(self.resource_version).url != self.url:
                    raise ValueError()
            else:
                _, _, version = cloudinary_version(self.resource_version)
                if (not isinstance(self.url, str) or not self.url.startswith('https://')
                        or f'/v{version}/' not in self.url):
                    raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise ValueError(f'invalid immutable {provider} binding') from None
