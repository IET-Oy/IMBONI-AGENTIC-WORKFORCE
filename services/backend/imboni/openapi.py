"""Print the API contract. The web client's types are generated from this output."""

import json

from imboni.core.config import Settings
from imboni.main import create_app

if __name__ == "__main__":
    unused = Settings(database_url="", supabase_url="", web_origin="")
    print(json.dumps(create_app(unused).openapi(), indent=2))
