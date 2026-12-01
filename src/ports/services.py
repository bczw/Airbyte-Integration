from abc import ABC, abstractmethod
from src.domain.entities import ConnectionConfig

class IStorageService(ABC):
    @abstractmethod
    def list_files(self, config: ConnectionConfig) -> list[dict]:
        """List files in the configured storage. Returns list of dicts with 'id', 'name', 'type'"""
        pass
        
    @abstractmethod
    def download_file(self, file_id: str, service_account_json: str) -> tuple[bytes, str]:
        """Download a specific file and return its binary content and mime type."""
        pass

class IAirbyteService(ABC):
    @abstractmethod
    def verify_connection(self) -> bool:
        """Verify the connection to the Airbyte server."""
        pass
        
    @abstractmethod
    def create_source(self, config: ConnectionConfig) -> str:
        """Create an Airbyte source using the provided connection config and return the Source ID."""
        pass

    @abstractmethod
    def list_sources(self) -> dict:
        """Fetch all Airbyte sources and return them as a dictionary."""
        pass

    @abstractmethod
    def create_local_destination(self, destination_name: str, destination_path: str) -> str:
        """Create a Local JSON/CSV destination in Airbyte."""
        pass

    @abstractmethod
    def create_connection(self, source_id: str, destination_id: str, connection_name: str) -> str:
        """Create a connection between a source and a destination."""
        pass
        
    @abstractmethod
    def sync_connection(self, connection_id: str) -> dict:
        """Trigger a sync for a connection."""
        pass