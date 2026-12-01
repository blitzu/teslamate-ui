"""Server HTTPS pentru internet (TlsServer): handshake TLS in firul conexiunii, limita de conexiuni simultane, inchidere "cu asteptare". Mutat verbatim din server.py (C4)."""
import socket
import ssl
import threading
from http.server import ThreadingHTTPServer


class TlsServer(ThreadingHTTPServer):
    """Server HTTPS pentru internet: handshake-ul TLS se face in firul conexiunii (cu timeout), nu in bucla de accept, si numarul de conexiuni simultane e limitat."""
    daemon_threads = True
    request_queue_size = 64
    max_conn = 80

    def __init__(self, addr, handler, holder):
        super().__init__(addr, handler)
        self.holder = holder
        self.sem = threading.BoundedSemaphore(self.max_conn)

    def process_request(self, request, client_address):
        if not self.sem.acquire(blocking=False):
            return self.shutdown_request(request)                       # prea multe conexiuni deschise: refuzam
        try:
            super().process_request(request, client_address)
        except Exception:  # noqa
            self.sem.release()
            raise

    def finish_request(self, request, client_address):
        try:
            request.settimeout(15)
            tls = self.holder.ctx.wrap_socket(request, server_side=True)
        except Exception:  # noqa
            self.sem.release()
            return                                                      # handshake esuat (client vechi, scanner...): nimic de raportat
        try:
            if tls.selected_alpn_protocol() == 'acme-tls/1' or getattr(self.holder, 'challenge_only', False):
                return                                                  # validare Let's Encrypt (TLS-ALPN-01) sau emitere in curs: handshake-ul a fost tot raspunsul, aplicatia nu se serveste
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                self.linger_close(tls)
            finally:
                self.sem.release()

    @staticmethod
    def linger_close(tls):
        """Inchidere "cu asteptare": FIN dupa raspuns, apoi golim ce mai trimite clientul (de ex. corpul unui POST respins devreme cu 401/403/421) si abia apoi inchidem. Fara asta, date
        necitite la close() fac TCP sa trimita RST si clientul poate pierde raspunsul."""
        try:
            tls.shutdown(socket.SHUT_WR)
            tls.settimeout(1.0)
            left = 262144
            while left > 0:
                c = tls.recv(8192)
                if not c:
                    break
                left -= len(c)
        except (OSError, ssl.SSLError):
            pass
        finally:
            try:
                tls.close()
            except OSError:
                pass
