import sys
import os
import shutil
import tempfile
import threading
from pathlib import Path
import pytest
from werkzeug.serving import make_server

# Add backend directory and tests directory to sys.path
backend_dir = Path(__file__).parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
tests_dir = Path(__file__).parent
if str(tests_dir) not in sys.path:
    sys.path.insert(0, str(tests_dir))

from config import Config
from app import create_app

class TestConfig(Config):
    TESTING = True
    USE_MOCKS = True
    PAIRING_CODE_TTL_SECONDS = 300
    ARM_TIMEOUT_SECONDS = 0.05
    ADMIN_PASSWORD = "test_admin_password_1234"
    AGENT_TOKEN = "test_agent_token_1234567890abcdef"

@pytest.fixture
def temp_data_dir():
    temp_dir = tempfile.mkdtemp()
    yield Path(temp_dir)
    shutil.rmtree(temp_dir, ignore_errors=True)

@pytest.fixture
def app(temp_data_dir):
    class AppTestConfig(TestConfig):
        DATA_DIR = str(temp_data_dir)
    app = create_app(AppTestConfig, start_mdns=False)
    yield app

@pytest.fixture
def client(app):
    return app.test_client()

@pytest.fixture(scope="function")
def live_server(temp_data_dir):
    """Spins up a lightweight live HTTP/WS server for real WebSocket testing."""
    class LiveTestConfig(TestConfig):
        DATA_DIR = str(temp_data_dir)

    test_app = create_app(LiveTestConfig, start_mdns=False)
    server = make_server("127.0.0.1", 0, test_app, threaded=True)
    port = server.port

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield {
        "app": test_app,
        "port": port,
        "http_url": f"http://127.0.0.1:{port}",
        "ws_url": f"ws://127.0.0.1:{port}/ws/device",
        "agent_ws_url": f"ws://127.0.0.1:{port}/ws/agent"
    }

    server.shutdown()
    thread.join(timeout=2.0)

@pytest.fixture
def auth_client(client):
    """Flask test client already authenticated with an admin session and CSRF token."""
    res = client.post(
        "/api/admin/login",
        json={"password": "test_admin_password_1234"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res.status_code == 200
    csrf = res.get_json()["csrf_token"]
    client.csrf_token = csrf
    return client

def get_admin_session(http_url, password="test_admin_password_1234"):
    """Creates an authenticated requests.Session with session cookie and CSRF token."""
    import requests
    s = requests.Session()
    port = http_url.split(":")[-1].replace("/", "")
    res = s.post(
        f"{http_url}/api/admin/login",
        json={"password": password},
        headers={"Host": f"127.0.0.1:{port}"},
        timeout=5
    )
    assert res.status_code == 200
    csrf_token = res.json()["csrf_token"]
    s.headers.update({
        "X-CSRF-Token": csrf_token,
        "Host": f"127.0.0.1:{port}"
    })
    return s
