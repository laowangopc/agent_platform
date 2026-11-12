"""Loopback-only SSH access to the dedicated UAP TLS listener."""
import argparse
import json
import select
import socketserver
import threading
from shared_host_deploy import connect, WORK, write

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=19443)
    args=parser.parse_args()
    if not 1024<=args.port<=65535: raise ValueError('Use an unprivileged local port')
    ssh=connect(); transport=ssh.get_transport()
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            channel=transport.open_channel('direct-tcpip',('127.0.0.1',9443),self.client_address,timeout=10)
            try:
                while transport.is_active():
                    readable,_,_=select.select([self.request,channel],[],[],5)
                    if self.request in readable:
                        raw=self.request.recv(65536)
                        if not raw: break
                        channel.sendall(raw)
                    if channel in readable:
                        raw=channel.recv(65536)
                        if not raw: break
                        self.request.sendall(raw)
            finally: channel.close()
    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address=True
        daemon_threads=True
    with Server(('127.0.0.1',args.port),Handler) as server:
        import os
        write(WORK/'local-tunnel.json',{'status':'RUNNING','pid':os.getpid(),'localHost':'127.0.0.1',
            'localPort':args.port,'remoteHost':'127.0.0.1','remotePort':9443,
            'purpose':'Dedicated UAP TLS access; key loaded in memory; no server configuration changes'})
        def monitor():
            while transport.is_active():
                if threading.Event().wait(5): break
            server.shutdown()
        threading.Thread(target=monitor,daemon=True).start()
        try: server.serve_forever(poll_interval=.5)
        finally: ssh.close()

if __name__=='__main__': main()
