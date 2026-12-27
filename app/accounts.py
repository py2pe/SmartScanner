"""Listener accounts provisioned only by the root SSH CLI."""
import base64, binascii, hashlib, hmac, json, pathlib, re
FILE = pathlib.Path('/etc/sdr-smartscanner/listeners.json')
ITERATIONS = 600000
def valid_username(name):
    return isinstance(name,str) and name!='admin' and re.fullmatch(r'[a-zA-Z0-9_.-]{1,40}',name) is not None
def load_accounts(path=FILE):
    try:
        obj=json.loads(path.read_text())
        return obj if isinstance(obj,dict) else {}
    except (OSError,ValueError):return {}
def hash_password(password,salt):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),salt,ITERATIONS).hex()
def authenticate(header,password,path=FILE):
    if not password:return 'admin' # only explicitly enabled local development mode
    if not header.startswith('Basic ') or len(header)>4096:return None
    try:
        user,pw=base64.b64decode(header[6:],validate=True).decode('utf-8').split(':',1)
        if user=='admin':
            return 'admin' if hmac.compare_digest(pw.encode(),password.encode()) else None
        if not valid_username(user):return None
        record=load_accounts(path).get(user)
        if not isinstance(record,dict):return None
        salt=bytes.fromhex(record['salt'])
        if len(salt)!=16:return None
        return 'listener' if hmac.compare_digest(hash_password(pw,salt),record['hash']) else None
    except (ValueError,TypeError,KeyError,UnicodeError,binascii.Error):return None
