"""Optional: copy a Google Drive photo folder to your computer, with read-only access."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import re
import tempfile
import threading

ENV = Path('.env')  # in the folder you run the command from
SCOPE = ['https://www.googleapis.com/auth/drive.readonly']
FOLDER = 'application/vnd.google-apps.folder'
TYPES = {'image/jpeg', 'image/png'}


def download(destination, folder_name, service=None, fetch=None, workers=4):
    """Copy the JPEG and PNG files in the Drive folder `folder_name` into `destination`.

    Keeps names and subfolders, verifies Drive's checksum, and never replaces a file:
    a different photo with the same name is saved as "name (2)". Rerun to fetch what
    is missing. `fetch(service, item, stream)` can stand in for the Drive download.
    """
    fetch = fetch or _fetch
    local = threading.local()
    if service is None:
        service = _connect()
        new_service = _connect
    else:
        new_service = lambda: service
    photos, skipped = _find(service, folder_name)
    wanted = _missing(destination, photos)
    print(f'{len(photos)} photos in Drive, {len(wanted)} to download. Other files skipped: {skipped}', flush=True)

    def one(item, path):
        if not hasattr(local, 'service'):
            local.service = new_service()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.', suffix='.part', delete=False) as stream:
            partial = Path(stream.name)
        try:
            with partial.open('wb') as stream:
                fetch(local.service, item, stream)
            if item.get('md5Checksum') and _md5(partial) != item['md5Checksum']:
                raise RuntimeError('checksum does not match Drive')
            try:
                os.link(partial, path)  # atomic, and refuses to replace a file
            except FileExistsError:
                raise
            except OSError:  # drives without hard links, such as exFAT
                with path.open('xb') as out:
                    out.write(partial.read_bytes())
            path.chmod(0o444)
        finally:
            partial.unlink(missing_ok=True)

    errors = 0
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(one, item, path): path for item, path in wanted}
        for n, job in enumerate(as_completed(jobs), 1):
            if job.exception():
                errors += 1
                print(f'Failed: {jobs[job].name}: {job.exception()}', flush=True)
            if n % 50 == 0 or n == len(jobs):
                print(f'Downloading: {n}/{len(jobs)}', flush=True)
    if errors:
        raise SystemExit(f'{errors} downloads failed. Run the command again to retry them.')
    print(f'Done. Photos are in {destination}', flush=True)


def _safe(name):
    return re.sub(r'[\x00-\x1f/\\:*?"<>|]', '_', name).strip('. ')[:180] or 'unnamed'


def _md5(path):
    with path.open('rb') as stream:
        digest = hashlib.md5()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _find(service, folder_name):
    """Every photo under the folder, as (subfolder, item), and how many files were not photos."""
    escaped = folder_name.replace('\\', '\\\\').replace("'", "\\'")
    roots = list(_listing(service, f"trashed=false and mimeType='{FOLDER}' and name='{escaped}'"))
    if len(roots) != 1:
        raise SystemExit(f'Expected one Drive folder named "{folder_name}"; found {len(roots)}.')
    queue, photos, skipped = [(roots[0]['id'], Path())], [], 0
    while queue:
        folder, relative = queue.pop()
        for item in _listing(service, f"trashed=false and '{folder}' in parents"):
            if item['mimeType'] == FOLDER:
                queue.append((item['id'], relative / _safe(item['name'])))
            elif item['mimeType'] in TYPES:
                photos.append((relative, item))
            else:
                skipped += 1
    return photos, skipped


def _missing(destination, photos):
    """Choose a local name for each photo; return those not already on disk."""
    used, wanted = set(), []
    for relative, item in sorted(photos, key=lambda p: (str(p[0]), p[1]['name'], p[1]['id'])):
        name = Path(_safe(item['name']))
        if name.suffix.lower() not in {'.jpg', '.jpeg', '.png'}:
            name = Path(f"{name}{'.png' if item['mimeType'] == 'image/png' else '.jpg'}")
        path, number = destination / relative / name, 1
        # Compare names without case, since macOS and Windows treat A.jpg and a.jpg as one.
        while str(path).lower() in used or (path.exists() and _md5(path) != item.get('md5Checksum')):
            number += 1
            path = destination / relative / f'{name.stem} ({number}){name.suffix}'
        used.add(str(path).lower())
        if not path.exists():
            wanted.append((item, path))
    return wanted


def _listing(service, query):
    token = None
    while True:
        page = service.files().list(q=query, spaces='drive', pageSize=100,
            fields='nextPageToken,files(id,name,mimeType,md5Checksum)',
            pageToken=token, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        yield from page.get('files', [])
        token = page.get('nextPageToken')
        if not token:
            break


def _fetch(service, item, stream):
    from googleapiclient.http import MediaIoBaseDownload
    request = service.files().get_media(fileId=item['id'], supportsAllDrives=True)
    transfer = MediaIoBaseDownload(stream, request, chunksize=8 * 1024 * 1024)
    done = False
    while not done:
        _, done = transfer.next_chunk(num_retries=5)


def _connect():
    """Sign in through the browser once, then reuse the token saved in .env."""
    from dotenv import dotenv_values, set_key
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
    from googleapiclient.discovery import build

    values = {**dotenv_values(ENV), **os.environ}
    client, secret = values.get('GOOGLE_CLIENT_ID'), values.get('GOOGLE_CLIENT_SECRET')
    if not client or not secret:
        raise SystemExit('Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first (see README).')
    refresh = values.get('GOOGLE_REFRESH_TOKEN')
    if refresh:
        creds = Credentials(None, refresh_token=refresh, token_uri='https://oauth2.googleapis.com/token',
                            client_id=client, client_secret=secret, scopes=SCOPE)
        creds.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_config({'installed': {
            'client_id': client, 'client_secret': secret,
            'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
            'token_uri': 'https://oauth2.googleapis.com/token',
            'redirect_uris': ['http://localhost']}}, SCOPE)
        print('Approve read-only Drive access in the browser window.', flush=True)
        try:
            creds = flow.run_local_server(port=0, timeout_seconds=180,
                                          authorization_prompt_message='', prompt='consent')
        except WSGITimeoutError:
            raise SystemExit('Sign-in timed out. Run the command again and approve access in the browser.')
        if not creds.refresh_token:
            raise SystemExit('Google did not issue a refresh token.')
        set_key(str(ENV), 'GOOGLE_REFRESH_TOKEN', creds.refresh_token)
        ENV.chmod(0o600)
    return build('drive', 'v3', credentials=creds, cache_discovery=False)
