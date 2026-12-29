"""Print an API contract. The web clients' types are generated from this output.

Usage: python -m imboni.openapi [company|platform]
"""

import json
import sys

from pydantic import SecretStr

from imboni.core.config import PlatformSettings, Settings
from imboni.main import create_app
from imboni.platform.main import create_platform_app

if __name__ == "__main__":
    if sys.argv[1:] == ["platform"]:
        app = create_platform_app(
            PlatformSettings(platform_database_url="", supabase_url="", admin_origin="")
        )
    else:
        app = create_app(
            Settings(
                database_url="",
                supabase_url="",
                web_origin="",
                supabase_secret_key=SecretStr(""),
            )
        )
    print(json.dumps(app.openapi(), indent=2))
