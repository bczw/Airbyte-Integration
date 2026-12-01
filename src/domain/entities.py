from pydantic import BaseModel
from typing import Optional

class ConnectionConfig(BaseModel):
    storage_type: str
    source_name: str
    folder_url: str
    # Either service account json or oauth details should be provided
    service_account_json: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    refresh_token: Optional[str] = None