import json
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
import re

from src.ports.services import IStorageService
from src.domain.entities import ConnectionConfig

import io
from googleapiclient.http import MediaIoBaseDownload

class GoogleDriveAdapter(IStorageService):
    def list_files(self, config: ConnectionConfig) -> list[dict]:
        try:
            if config.refresh_token and config.client_id and config.client_secret:
                creds = Credentials(
                    token=None,
                    refresh_token=config.refresh_token,
                    client_id=config.client_id,
                    client_secret=config.client_secret,
                    token_uri="https://oauth2.googleapis.com/token",
                    scopes=['https://www.googleapis.com/auth/drive.readonly']
                )
            elif config.service_account_json:
                # Parse the service account JSON
                credentials_info = json.loads(config.service_account_json)
                
                # Create credentials object
                creds = service_account.Credentials.from_service_account_info(
                    credentials_info,
                    scopes=['https://www.googleapis.com/auth/drive.readonly']
                )
            else:
                raise Exception("No valid credentials provided for Google Drive.")

            # Build the Drive service
            service = build('drive', 'v3', credentials=creds)

            if config.folder_url == 'root' or not config.folder_url:
                folder_id = 'root'
            else:
                # Extract the folder ID from the URL
                match = re.search(r'folders/([a-zA-Z0-9_-]+)', config.folder_url)
                if match:
                    folder_id = match.group(1)
                else:
                    # Fallback: maybe the URL is just the ID directly
                    folder_id = config.folder_url.split('/')[-1]

            # Query the Drive API
            query = f"'{folder_id}' in parents and trashed=false"
            results = service.files().list(
                q=query,
                fields="files(id, name, mimeType)",
                pageSize=100
            ).execute()

            items = results.get('files', [])
            
            files = []
            for item in items:
                is_folder = item['mimeType'] == 'application/vnd.google-apps.folder'
                files.append({
                    "id": item['id'],
                    "name": item['name'],
                    "mimeType": item['mimeType'],
                    "is_folder": is_folder,
                    "display_name": f"{'📁 ' if is_folder else '📄 '}{item['name']}"
                })
                
            return files

        except Exception as e:
            raise Exception(f"Failed to list Google Drive files: {str(e)}")

    def download_file(self, file_id: str, credentials_data: dict) -> tuple[bytes, str]:
        try:
            if credentials_data.get('refresh_token') and credentials_data.get('client_id') and credentials_data.get('client_secret'):
                creds = Credentials(
                    token=None,
                    refresh_token=credentials_data['refresh_token'],
                    client_id=credentials_data['client_id'],
                    client_secret=credentials_data['client_secret'],
                    token_uri="https://oauth2.googleapis.com/token",
                    scopes=['https://www.googleapis.com/auth/drive.readonly']
                )
            elif credentials_data.get('service_account_json'):
                credentials_info = json.loads(credentials_data['service_account_json'])
                creds = service_account.Credentials.from_service_account_info(
                    credentials_info,
                    scopes=['https://www.googleapis.com/auth/drive.readonly']
                )
            else:
                raise Exception("No valid credentials provided for download.")
            service = build('drive', 'v3', credentials=creds)

            # First get the file metadata to get the filename and mimeType
            file_meta = service.files().get(fileId=file_id, fields="name, mimeType").execute()
            mime_type = file_meta.get('mimeType', 'application/octet-stream')

            # Google Workspace documents (Docs, Sheets, Slides) cannot be downloaded directly
            # They must be exported. Let's do a simple check.
            request = None
            filename = file_meta.get('name', 'downloaded_file')

            if mime_type.startswith('application/vnd.google-apps.'):
                # Map Google Workspace types to standard formats
                export_mime_type = 'application/pdf'  # Default to PDF for G-Suite docs
                extension = '.pdf'
                
                if mime_type == 'application/vnd.google-apps.document':
                    export_mime_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
                    extension = '.docx'
                elif mime_type == 'application/vnd.google-apps.spreadsheet':
                    export_mime_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                    extension = '.xlsx'
                elif mime_type == 'application/vnd.google-apps.presentation':
                    export_mime_type = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
                    extension = '.pptx'
                
                # Append extension if not present so OS knows how to open it
                if not filename.endswith(extension):
                    filename += extension
                    
                request = service.files().export_media(fileId=file_id, mimeType=export_mime_type)
            else:
                # Regular file
                request = service.files().get_media(fileId=file_id)

            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                status, done = downloader.next_chunk()

            return fh.getvalue(), filename
        except Exception as e:
            raise Exception(f"Failed to download Google Drive file: {str(e)}")