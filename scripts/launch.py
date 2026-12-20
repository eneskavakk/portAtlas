"""Çift tıklamayla kalıcı, yalnızca yerel PortAtlas sunucusunu başlat."""
from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import webbrowser

HOST = "127.0.0.1"


def install_requirements():
    if sys.version_info < (3, 11) or sys.prefix == sys.base_prefix:
        raise SystemExit("Python 3.11 veya üstüyle oluşturulmuş bir sanal ortam gerekli.")
    requirements = Path("requirements.txt").read_bytes()
    marker = Path(sys.prefix) / ".portatlas-requirements"
    if marker.is_file() and marker.read_bytes() == requirements:
        return
    print("PortAtlas bağımlılıkları hazırlanıyor...", flush=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", "requirements.txt"], check=True)
    marker.write_bytes(requirements)


def already_running(port):
    connection = HTTPConnection(HOST, port, timeout=2)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        return response.status == 200 and b"<title>PortAtlas " in response.read(4096)
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def main():
    try:
        port = int(os.getenv("PORTATLAS_PORT") or "8000")
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise SystemExit("PORTATLAS_PORT 1 ile 65535 arasında olmalı.") from None
    url = f"http://{HOST}:{port}/"
    # Veritabanını veya zamanlayıcıyı açmadan önce portu ayır.
    with socket.socket() as listener:
        if os.name != "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, port))
        except OSError as exc:
            if not already_running(port):
                raise SystemExit(f"{port} portu açılamadı. PORTATLAS_PORT ile başka bir port seçin. {exc}") from None
            print(f"PortAtlas zaten çalışıyor. {url}")
            webbrowser.open(url)
            return

        install_requirements()
        import uvicorn

        database = Path("data/portatlas.db")
        if "PORTATLAS_DB" not in os.environ and not database.exists():
            from scripts.network_demo import seed_network
            seed_network(database)

        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(f"PortAtlas hazır. {url}   Durdurmak için Ctrl+C", flush=True)
                    Thread(target=webbrowser.open, args=(url,), daemon=True).start()

        server = LocalServer(uvicorn.Config("backend.main:app", host=HOST, port=port))
        server.run(sockets=[listener])
        if not server.started:
            raise SystemExit("PortAtlas başlatılamadı.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
