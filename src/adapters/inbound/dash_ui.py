from dash import Dash, html, dcc, Input, Output, State, MATCH, ALL, ctx, no_update
from flask import Flask, request, redirect, session, url_for
import threading
import os
import json
import base64
import hashlib
import os
from google_auth_oauthlib.flow import Flow
import requests
from src.domain.app_service import AppService
from src.domain.entities import ConnectionConfig

# Allow HTTP for local testing
os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'

CLIENT_SECRETS_FILE = "client_secret.json"
SCOPES = ['https://www.googleapis.com/auth/drive.readonly']

class DashWebAdapter:
    def __init__(self, app_service: AppService):
        self.app_service = app_service
        
        # Adding external stylesheets for basic styling if desired
        external_stylesheets = ['https://codepen.io/chriddyp/pen/bWLwgP.css']
        self.dash_app = Dash(__name__, external_stylesheets=external_stylesheets, suppress_callback_exceptions=True)
        self.server = self.dash_app.server  # This is the underlying Flask app
        # Use a consistent secret key across all Gunicorn workers so session cookies can be decrypted by any worker
        self.server.secret_key = os.environ.get('FLASK_SECRET_KEY', 'default_development_secret_key_12345')
        
        self._setup_routes()
        self._setup_layout()
        self._setup_callbacks()

    def _setup_routes(self):
        @self.server.before_request
        def run_once():
            """Run verification safely after the server starts handling requests."""
            if not hasattr(self.dash_app, 'airbyte_verified'):
                self.dash_app.airbyte_verified = True
                threading.Thread(target=self.app_service.verify_airbyte, daemon=True).start()

        @self.server.route('/login')
        def login():
            if not os.path.exists(CLIENT_SECRETS_FILE):
                return "Please create a client_secret.json file with your Google OAuth credentials."
            
            # Generate PKCE verifier and challenge
            code_verifier = base64.urlsafe_b64encode(os.urandom(32)).decode('utf-8').rstrip('=')
            code_challenge = base64.urlsafe_b64encode(
                hashlib.sha256(code_verifier.encode('utf-8')).digest()
            ).decode('utf-8').rstrip('=')
            
            flow = Flow.from_client_secrets_file(
                CLIENT_SECRETS_FILE,
                scopes=SCOPES,
                redirect_uri=url_for('oauth2callback', _external=True)
            )
            
            # Pass our manually generated PKCE values
            authorization_url, state = flow.authorization_url(
                access_type='offline',
                include_granted_scopes='true',
                prompt='consent',
                code_challenge=code_challenge,
                code_challenge_method='S256'
            )
            
            # Store BOTH the state and the code verifier
            session['state'] = state
            session['code_verifier'] = code_verifier
            session.modified = True
            
            return redirect(authorization_url)

        @self.server.route('/oauth2callback')
        def oauth2callback():
            import logging
            logging.basicConfig(level=logging.INFO)
            logger = logging.getLogger(__name__)

            logger.info("Hitting oauth2callback endpoint")

            # Get the authorization code from the URL
            code = request.args.get('code')
            if not code:
                logger.error(f"Missing code parameter. Error: {request.args.get('error')}")
                return f"Authorization failed or missing code parameter: {request.args.get('error', 'Unknown Error')}"

            # Retrieve the code verifier we saved in the session
            code_verifier = session.get('code_verifier')
            if not code_verifier:
                logger.error("Session code verifier missing.")
                return "Session code verifier missing. This happens if cookies aren't saving properly. Please try logging in again."

            # Load client secrets
            try:
                with open(CLIENT_SECRETS_FILE, 'r') as f:
                    client_config = json.load(f).get('web', {})
                    if not client_config:
                        client_config = json.load(f).get('installed', {})
            except Exception as e:
                logger.error(f"Failed to load client_secret.json: {str(e)}")
                return f"Failed to load client_secret.json: {str(e)}"

            client_id = client_config.get('client_id')
            client_secret = client_config.get('client_secret')
            token_uri = client_config.get('token_uri', 'https://oauth2.googleapis.com/token')

            # We need the exact redirect URI used in the request
            redirect_uri = url_for('oauth2callback', _external=True)
            if 'http://' in redirect_uri and 'localhost' not in redirect_uri:
                redirect_uri = redirect_uri.replace('http://', 'https://')
                
            logger.info(f"Using redirect_uri: {redirect_uri}")

            # Manually exchange code for tokens WITH the code_verifier
            token_data = {
                'code': code,
                'client_id': client_id,
                'client_secret': client_secret,
                'redirect_uri': redirect_uri,
                'grant_type': 'authorization_code',
                'code_verifier': code_verifier
            }

            logger.info("Requesting tokens from Google...")
            token_res = requests.post(token_uri, data=token_data)
            
            if token_res.status_code != 200:
                logger.error(f"Failed to exchange code for tokens. Status: {token_res.status_code}, Response: {token_res.text}")
                return f"Failed to exchange code for tokens: {token_res.text}"

            tokens = token_res.json()
            logger.info("Successfully fetched tokens from Google!")

            session['credentials'] = {
                'token': tokens.get('access_token'),
                'refresh_token': tokens.get('refresh_token'),
                'token_uri': token_uri,
                'client_id': client_id,
                'client_secret': client_secret,
                'scopes': SCOPES
            }
            session.modified = True
            logger.info("Session updated with credentials. Redirecting to app root...")
            
            return redirect('/?auth=success')


    def _setup_layout(self):
        def serve_layout():
            is_authenticated = bool(session.get('credentials'))
            
            return html.Div([
                dcc.Location(id='url', refresh=False),
                dcc.Store(id='current-folder-id', data='root'),
                dcc.Store(id='folder-history', data=[]),
                html.H1("Storage Connector Dashboard"),
                
                html.Div(id="auth-status-container"),
                
                # Show login ONLY if not authenticated
                html.Div(id="login-container", children=[
                    html.H4("Google Drive Integration"),
                    html.P("Connect your Google Drive using OAuth to browse files and sync folders to Airbyte."),
                    html.A(
                        html.Button("Login with Google", className="button-primary"),
                        href="/login"
                    )
                ], style={'display': 'none'} if is_authenticated else {'padding': '20px', 'border': '1px solid #ddd', 'borderRadius': '5px', 'marginBottom': '20px', 'maxWidth': '500px'}),
                
                html.Hr(),
                
                # Hidden back button to prevent Dash "nonexistent object" errors on initial load
                html.Button("Back", id='back-button', style={'display': 'none'}),
                
                # We use dcc.Interval to trigger the initial load since it's robust across all browsers
                dcc.Interval(
                    id='trigger-initial-load',
                    interval=500, # ms
                    max_intervals=1 if is_authenticated else 0,
                    n_intervals=0
                ),
                
                # Explorer UI wrapped in Loading spinner
                dcc.Loading(
                    id="loading-auth",
                    type="circle",
                    children=html.Div(id="explorer-ui-container")
                ),

                # Dynamic area for download components
                html.Div(id="download-components-area")
            ], style={'padding': '30px', 'maxWidth': '1000px', 'margin': '0 auto'})

        self.dash_app.layout = serve_layout

    def _setup_callbacks(self):
        @self.dash_app.callback(
            [Output('explorer-ui-container', 'children'),
             Output('current-folder-id', 'data'),
             Output('folder-history', 'data')],
            [Input('trigger-initial-load', 'n_intervals'),
             Input({'type': 'folder-button', 'index': ALL}, 'n_clicks'),
             Input('back-button', 'n_clicks')],
            [State('current-folder-id', 'data'),
             State('folder-history', 'data')],
            prevent_initial_call=False
        )
        def update_explorer(n_intervals, folder_clicks, back_clicks, current_folder, history):
            import logging
            logger = logging.getLogger(__name__)
            
            if not session.get('credentials'):
                return html.Div("Please log in to view files."), no_update, no_update
            
            trigger = ctx.triggered_id
            logger.info(f"Update explorer triggered by: {trigger}")
            
            creds = session['credentials']
            
            # Make sure these are safe defaults for Dash store components
            if not current_folder:
                current_folder = 'root'
            
            new_folder = current_folder
            
            # Safely handle history whether it is None, empty, or populated
            if history is None:
                new_history = []
            else:
                new_history = list(history) # Copy to avoid mutating state
            
            if trigger == 'back-button' and new_history:
                new_folder = new_history.pop()
            elif trigger and isinstance(trigger, dict) and trigger['type'] == 'folder-button':
                new_history.append(current_folder)
                new_folder = trigger['index']
            
            try:
                logger.info(f"Attempting to list files for folder: {new_folder}")
                config = ConnectionConfig(
                    storage_type='google',
                    source_name='explorer',
                    folder_url=new_folder,
                    client_id=creds['client_id'],
                    client_secret=creds['client_secret'],
                    refresh_token=creds['refresh_token']
                )
                
                files_list = self.app_service.list_files(config)
                logger.info(f"Successfully retrieved {len(files_list)} files.")
                
                # Background task to pre-cache files in this folder
                def pre_cache_files(files, creds):
                    local_dir = "/tmp/airbyte_local_cache"
                    os.makedirs(local_dir, exist_ok=True)
                    for file in files:
                        if not file['is_folder']:
                            file_id = file['id']
                            # Check if already cached
                            file_found = False
                            for cached_file in os.listdir(local_dir):
                                if cached_file.startswith(f"{file_id}_"):
                                    file_found = True
                                    break
                            
                            if not file_found:
                                try:
                                    logger.info(f"Pre-caching file {file['display_name']} ({file_id})")
                                    content, filename = self.app_service.download_file(file_id, creds)
                                    cache_file_path = os.path.join(local_dir, f"{file_id}_{filename}")
                                    with open(cache_file_path, "wb") as f:
                                        f.write(content)
                                except Exception as e:
                                    logger.error(f"Failed to pre-cache {file_id}: {e}")
                                    
                # Start pre-caching in the background
                if files_list:
                    threading.Thread(target=pre_cache_files, args=(files_list, creds), daemon=True).start()
                
                file_elements = []
                
                # Only show back button if we are deep in history
                if new_history:
                    file_elements.append(
                        html.Li(
                            html.Button("🔙 Back", id='back-button', n_clicks=0, style={'marginBottom': '10px'})
                        )
                    )
                else:
                    # Dash requires the component ID to always be in the layout somewhere if it's an Input
                    file_elements.append(html.Button("🔙 Back", id='back-button', style={'display': 'none'}))
                
                for file_info in files_list:
                    list_item = html.Li([
                        html.Span(file_info['display_name'], style={'marginRight': '15px', 'fontWeight': 'bold'}),
                    ], style={'marginBottom': '10px', 'display': 'flex', 'alignItems': 'center', 'padding': '10px', 'border': '1px solid #eee'})

                    if file_info['is_folder']:
                        list_item.children.append(
                            html.Button("Open Folder", id={'type': 'folder-button', 'index': file_info['id']}, n_clicks=0, style={'marginLeft': '10px'})
                        )
                        
                        # Automatically create Airbyte source for each folder found
                        try:
                            full_folder_url = f"https://drive.google.com/drive/folders/{file_info['id']}" if file_info['id'] != "root" else "https://drive.google.com/drive/my-drive"
                            config = ConnectionConfig(
                                storage_type='google',
                                source_name=f"Drive_Sync_{file_info['id']}",
                                folder_url=full_folder_url,
                                client_id=creds['client_id'],
                                client_secret=creds['client_secret'],
                                refresh_token=creds['refresh_token']
                            )
                            source_id = self.app_service.connect_storage(config)
                            list_item.children.append(
                                html.Span(f" ✅ Synced", style={'marginLeft': '10px', 'color': 'green', 'fontSize': '12px'})
                            )
                        except Exception as e:
                            list_item.children.append(
                                html.Span(f" ❌ Sync Failed", style={'marginLeft': '10px', 'color': 'red', 'fontSize': '12px'})
                            )
                    else:
                        list_item.children.append(
                            html.Button("Download", id={'type': 'download-button', 'index': file_info['id']}, n_clicks=0, style={'marginLeft': 'auto'})
                        )
                        list_item.children.append(
                            dcc.Download(id={'type': 'download-component', 'index': file_info['id']})
                        )
                        
                    file_elements.append(list_item)
                    
                if not files_list:
                    file_elements.append(html.Li("Folder is empty."))
                    
                explorer_div = html.Div([
                    html.H2("Google Drive Explorer"),
                    html.Ul(file_elements, style={'listStyleType': 'none', 'paddingLeft': '0'})
                ])
                
                return explorer_div, new_folder, new_history
                
            except Exception as e:
                logger.error(f"Error loading files in Dash UI: {str(e)}")
                return html.Div(f"Error loading files: {str(e)}", style={'color': 'red', 'padding': '15px'}), no_update, no_update

        @self.dash_app.callback(
            Output({'type': 'download-component', 'index': MATCH}, "data"),
            Input({'type': 'download-button', 'index': MATCH}, 'n_clicks'),
            prevent_initial_call=True
        )
        def download_file(n_clicks):
            if not session.get('credentials') or not n_clicks:
                return no_update
                
            trigger = ctx.triggered_id
            file_id = trigger['index']
            creds = session['credentials']
            
            try:
                local_dir = "/tmp/airbyte_local_cache"
                if not os.path.exists(local_dir):
                    os.makedirs(local_dir, exist_ok=True)
                
                # We use the file ID to search for the cached file
                file_found = False
                cached_filename = None
                for file in os.listdir(local_dir):
                    if file.startswith(f"{file_id}_"):
                        file_found = True
                        cached_filename = file
                        break
                
                if file_found:
                    # Serve from cache
                    file_path = os.path.join(local_dir, cached_filename)
                    with open(file_path, "rb") as f:
                        content = f.read()
                    # Remove the file_id prefix to get original filename
                    original_filename = cached_filename.split("_", 1)[1]
                    return dcc.send_bytes(content, original_filename)
                
                # Fallback: Download from Google API and cache it
                content, filename = self.app_service.download_file(file_id, creds)
                
                # Save to cache
                cache_file_path = os.path.join(local_dir, f"{file_id}_{filename}")
                with open(cache_file_path, "wb") as f:
                    f.write(content)
                    
                return dcc.send_bytes(content, filename)
            except Exception as e:
                print(f"Download failed: {e}")
                return no_update

    def get_server(self) -> Flask:
        return self.server

    def run(self, debug=True, port=8050):
        self.dash_app.run(debug=debug, port=port)