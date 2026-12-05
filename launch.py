import threading, webbrowser
from server import Handler, ThreadingHTTPServer
if __name__ == '__main__':
    srv=ThreadingHTTPServer(('127.0.0.1',8000),Handler)
    print('http://127.0.0.1:8000',flush=True)
    threading.Timer(.35,lambda:webbrowser.open('http://127.0.0.1:8000')).start()
    try:srv.serve_forever()
    except KeyboardInterrupt:pass
    finally:srv.server_close()
