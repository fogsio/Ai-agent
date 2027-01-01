"""Print one new data encryption key for rotation."""
from __future__ import annotations

import base64
import os

print("DATA_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(os.urandom(32)).decode())
