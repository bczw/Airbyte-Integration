import os
import logging
from dotenv import load_dotenv
from src.domain.entities import ConnectionConfig
from src.adapters.outbound.airbyte import AirbyteAdapter
from src.adapters.outbound.google_drive import GoogleDriveAdapter
from src.domain.app_service import AppService
from src.adapters.inbound.dash_ui import DashWebAdapter

# 1. Load Configuration
load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

airbyte_url = os.getenv("AIRBYTE_API_URL", "http://host.docker.internal:8000/api/public/v1")
airbyte_user = os.getenv("AIRBYTE_USERNAME", "airbyte")
airbyte_pass = os.getenv("AIRBYTE_PASSWORD", "password")

# 2. Instantiate Outbound Adapters (Ports Implementation)
airbyte_adapter = AirbyteAdapter(
    api_url=airbyte_url,
    username=airbyte_user,
    password=airbyte_pass
)
google_drive_adapter = GoogleDriveAdapter()

# 3. Instantiate Domain Services
app_service = AppService(
    airbyte_service=airbyte_adapter,
    storage_service=google_drive_adapter
)

# 4. Instantiate Inbound Adapters (UI / Web)
dash_adapter = DashWebAdapter(
    app_service=app_service
)

# 5. Export underlying server for Gunicorn
server = dash_adapter.get_server()

if __name__ == '__main__':
    dash_adapter.run(debug=True, port=8050)