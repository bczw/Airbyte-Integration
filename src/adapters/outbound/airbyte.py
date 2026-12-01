import requests
import logging
import json
import airbyte_api
from airbyte_api import api, models
from src.ports.services import IAirbyteService
from src.domain.entities import ConnectionConfig

logger = logging.getLogger(__name__)

class AirbyteAdapter(IAirbyteService):
    def __init__(self, api_url: str, username: str, password: str):
        self.api_url = api_url.rstrip('/')
        self.username = username
        self.password = password
        
        # Initialize SDK Client
        self.client = airbyte_api.AirbyteAPI(
            server_url=self.api_url,
            security=models.Security(
                basic_auth=models.SchemeBasicAuth(
                    username=self.username,
                    password=self.password
                )
            )
        )

    def verify_connection(self) -> bool:
        """Verify the connection to the Airbyte server."""
        logger.info("Verifying Airbyte connection...")
        try:
            # We verify the SDK's base URL and credentials directly using a standard requests check
            # against the workspaces endpoint.
            workspaces_url = f"{self.api_url}/workspaces"
            
            response = requests.get(
                workspaces_url, 
                auth=(self.username, self.password),
                timeout=5
            )
            
            if response.status_code == 200:
                data = response.json()
                workspaces = data.get('data', [])
                logger.info("✅ Successfully connected and authenticated to Airbyte server!")
                logger.info(f"Found {len(workspaces)} workspaces.")
                return True
            elif response.status_code == 401:
                logger.error("❌ Connected to Airbyte, but authentication failed! Check username/password.")
                return False
            else:
                logger.warning(f"⚠️ Connected to Airbyte but got status code: {response.status_code}")
                return False
        except Exception as e:
            logger.error(f"❌ Failed to connect to Airbyte server: {e}")
            return False

    def create_source(self, config: ConnectionConfig) -> str:
        """Create a Google Drive source using the Service Account JSON and return the Source ID."""
        logger.info("Attempting to create Airbyte source...")
        
        try:
            # First, fetch the default workspace ID (we'll just take the first one available)
            # Using raw requests to avoid SDK request object type errors
            workspaces_url = f"{self.api_url}/workspaces"
            workspaces_res = requests.get(
                workspaces_url, 
                auth=(self.username, self.password),
                timeout=30
            )
            workspaces_res.raise_for_status()
            
            workspaces_data = workspaces_res.json().get('data', [])
            workspace_id = ""
            
            if workspaces_data:
                workspace_id = workspaces_data[0].get('workspaceId')
            
            if not workspace_id:
                raise Exception("No workspace found to create the source in.")

            # Create the source using the provided JSON
            # The Airbyte Google Drive connector expects the credentials as shown in the docs
            # Since the API models might differ based on Airbyte version, we can pass it as a raw dictionary/JSON
            # or use the strongly-typed `SourceGoogleDrive` if available.
            
            # Determine authentication method based on provided credentials
            # Due to Airbyte SDK version variations, we use raw dictionaries for the configuration
            # to bypass Pydantic 'has no attribute' errors while adhering to the API spec.
            credentials_config = None
            if config.refresh_token and config.client_id and config.client_secret:
                credentials_config = {
                    "auth_type": "Client",
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "refresh_token": config.refresh_token
                }
            elif config.service_account_json:
                credentials_config = {
                    "auth_type": "Service",
                    "service_account_info": config.service_account_json
                }
            else:
                raise Exception("No valid credentials provided for creating Airbyte source.")

            logger.info("Sending create source request to Airbyte using SDK...")
            
            # Using raw API request to avoid strictly typed model incompatibilities
            # We construct the JSON body that the Airbyte API natively expects
            create_source_url = f"{self.api_url}/sources"
            payload = {
                "name": config.source_name,
                "workspaceId": workspace_id,
                "configuration": {
                    "sourceType": "google-drive",
                    "credentials": credentials_config,
                    "folder_url": config.folder_url,
                    "streams": [
                        {
                            "name": "google_drive_stream",
                            "globs": ["**/*"],
                            "format": {
                                "filetype": "unstructured",
                                "skip_unprocessable_files": True
                            }
                        }
                    ]
                }
            }
            
            headers = {"Content-Type": "application/json"}
            res = requests.post(
                create_source_url, 
                json=payload, 
                headers=headers,
                auth=(self.username, self.password),
                timeout=60
            )
            
            if res.status_code != 200:
                raise Exception(f"API Error {res.status_code}: {res.text}")
            
            response_data = res.json()
            source_id = response_data.get('sourceId')
            
            if source_id:
                logger.info(f"✅ Successfully created Airbyte Source via raw API! ID: {source_id}")
                return source_id
            else:
                raise Exception("Failed to create source: no sourceId returned")
            
        except Exception as e:
            logger.error(f"❌ Failed to create Airbyte source: {str(e)}")
            raise e

    def list_sources(self) -> dict:
        """Fetch all Airbyte sources and return them as a dictionary."""
        logger.info("Fetching all Airbyte sources...")
        try:
            # First, fetch all available workspace IDs
            workspaces_url = f"{self.api_url}/workspaces"
            workspaces_res = requests.get(
                workspaces_url, 
                auth=(self.username, self.password),
                timeout=30
            )
            workspaces_res.raise_for_status()
            
            workspaces_data = workspaces_res.json().get('data', [])
            workspace_ids = [w.get('workspaceId') for w in workspaces_data if w.get('workspaceId')]
            
            if not workspace_ids:
                return {"data": []}

            # The API expects a list of strings, sometimes joined by commas in a single string 
            # as seen in the SDK docs, so we'll pass it as such
            workspace_ids_str = ",".join(workspace_ids)

            req = api.ListSourcesRequest(
                workspace_ids=[workspace_ids_str]
            )
            res = self.client.sources.list_sources(request=req)
            
            if res.sources_response is not None:
                return res.sources_response.to_dict()
            return {"data": []}
        except Exception as e:
            logger.error(f"❌ Failed to list Airbyte sources: {e}")
            raise e

    def create_local_destination(self, destination_name: str, destination_path: str) -> str:
        """Create a Local JSON/CSV destination in Airbyte."""
        logger.info(f"Attempting to create Airbyte local destination: {destination_name} at {destination_path}...")
        try:
            workspaces_url = f"{self.api_url}/workspaces"
            workspaces_res = requests.get(
                workspaces_url, 
                auth=(self.username, self.password),
                timeout=5
            )
            workspaces_res.raise_for_status()
            
            workspaces_data = workspaces_res.json().get('data', [])
            workspace_id = workspaces_data[0].get('workspaceId') if workspaces_data else None
            
            if not workspace_id:
                raise Exception("No workspace found to create the destination in.")

            create_destination_url = f"{self.api_url}/destinations"
            payload = {
                "name": destination_name,
                "workspaceId": workspace_id,
                "configuration": {
                    "destinationType": "local-json",
                    "destination_path": destination_path
                }
            }
            
            headers = {"Content-Type": "application/json"}
            res = requests.post(
                create_destination_url, 
                json=payload, 
                headers=headers,
                auth=(self.username, self.password),
                timeout=60
            )
            
            if res.status_code != 200:
                raise Exception(f"API Error {res.status_code}: {res.text}")
            
            response_data = res.json()
            destination_id = response_data.get('destinationId')
            
            if destination_id:
                logger.info(f"✅ Successfully created Airbyte Destination! ID: {destination_id}")
                return destination_id
            else:
                raise Exception("Failed to create destination: no destinationId returned")
                
        except Exception as e:
            logger.error(f"❌ Failed to create Airbyte destination: {str(e)}")
            raise e

    def create_connection(self, source_id: str, destination_id: str, connection_name: str) -> str:
        """Create a connection between a source and a destination."""
        logger.info(f"Attempting to create Airbyte connection: {connection_name}...")
        try:
            create_connection_url = f"{self.api_url}/connections"
            
            payload = {
                "name": connection_name,
                "sourceId": source_id,
                "destinationId": destination_id,
                "schedule": {
                    "scheduleType": "manual"
                },
                "status": "active"
            }
            
            headers = {"Content-Type": "application/json"}
            res = requests.post(
                create_connection_url, 
                json=payload, 
                headers=headers,
                auth=(self.username, self.password),
                timeout=60
            )
            
            if res.status_code != 200:
                raise Exception(f"API Error {res.status_code}: {res.text}")
            
            response_data = res.json()
            connection_id = response_data.get('connectionId')
            
            if connection_id:
                logger.info(f"✅ Successfully created Airbyte Connection! ID: {connection_id}")
                
                # Trigger a sync immediately
                self.sync_connection(connection_id)
                
                return connection_id
            else:
                raise Exception("Failed to create connection: no connectionId returned")
                
        except Exception as e:
            logger.error(f"❌ Failed to create Airbyte connection: {str(e)}")
            raise e
            
    def sync_connection(self, connection_id: str) -> dict:
        """Trigger a sync for a connection."""
        logger.info(f"Triggering sync for connection: {connection_id}...")
        try:
            sync_url = f"{self.api_url}/jobs"
            payload = {
                "connectionId": connection_id,
                "jobType": "sync"
            }
            headers = {"Content-Type": "application/json"}
            res = requests.post(
                sync_url,
                json=payload,
                headers=headers,
                auth=(self.username, self.password),
                timeout=60
            )
            
            if res.status_code != 200:
                raise Exception(f"API Error {res.status_code}: {res.text}")
                
            return res.json()
        except Exception as e:
            logger.error(f"❌ Failed to trigger sync: {str(e)}")
            raise e