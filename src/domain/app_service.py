from src.ports.services import IAirbyteService, IStorageService
from src.domain.entities import ConnectionConfig

class AppService:
    def __init__(self, airbyte_service: IAirbyteService, storage_service: IStorageService):
        self.airbyte_service = airbyte_service
        self.storage_service = storage_service
        
    def verify_airbyte(self) -> bool:
        return self.airbyte_service.verify_connection()
        
    def connect_storage(self, config: ConnectionConfig) -> str:
        """Configures the storage in Airbyte and returns the Source ID."""
        return self.airbyte_service.create_source(config)
        
    def list_files(self, config: ConnectionConfig) -> list[dict]:
        """Fetch the actual files from the storage provider using their API."""
        return self.storage_service.list_files(config)
        
    def download_file(self, file_id: str, service_account_json: str) -> tuple[bytes, str]:
        """Download a specific file from the storage provider."""
        return self.storage_service.download_file(file_id, service_account_json)