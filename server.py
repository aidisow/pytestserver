import json
import base64
import gzip
import io
import os
import socket
import ssl


SCATTERPROXY_AUTH_KEY = os.environ['AUTH_KEY']
TIMEOUT = int(os.environ.get('SCATTERPROXY_TIMEOUT','15'))

class ErrorUnauthorized(Exception):
    pass

class ErrorBadRequest(Exception):
    pass

def read_chunked_body(databytearray):
    chunk = databytearray
    while True:
        try:
            # have we reached the end?
            if chunk[:5] == b"0\r\n\r\n":
                return True
            # Read chunk size line
            chunk_size_end = chunk.find(b"\r\n")
            chunk_size = int(chunk[:chunk_size_end].decode('utf-8', errors='ignore').strip(),16)
            chunk_end = chunk_size_end + 2 + chunk_size + 2
            if chunk_end > len(chunk):
                return False
            chunk = chunk[chunk_end:]
        except:
            return False

    return True


def is_response_complete(data):
    """
    Check if the HTTP response is complete based on Content-Length.
    Returns True if the response is complete, False otherwise.
    """
    # Read headers
    index_headers_end = data.find(b"\r\n\r\n")
    if index_headers_end == -1:
        return False

    headers_part, body_part = data.split(b'\r\n\r\n', 1)

    # Parse headers
    headers = {}
    headers_part = headers_part.decode('utf-8', errors='ignore')
    for line in headers_part.split('\r\n'):
        if ':' in line:
            key, value = line.split(':', 1)
            headers[key.strip().lower()] = value.strip()

    if 'transfer-encoding' in headers and headers['transfer-encoding'].lower().strip() == 'chunked':
        return read_chunked_body(data[index_headers_end+4:])

    # Check for Content-Length header
    if 'content-length' not in headers:
        return False  # No Content-Length header, can't determine completeness

    try:
        content_length = int(headers['content-length'])
    except ValueError:
        return False  # Invalid Content-Length value

    # Check if the body is complete
    return len(body_part) >= content_length


def do_proxying_with_socket(hostname, port, data_to_send):
    try:
        # Connect to the real server
        server_socket = socket.create_connection((hostname, port), timeout=TIMEOUT)
        # Wrap server side (Proxy <-> Destination)
        server_context = ssl.create_default_context()
        ssl_server = server_context.wrap_socket(server_socket, server_hostname=hostname)

        ssl_server.setblocking(True)
        ssl_server.sendall(data_to_send)

        ssl_server.setblocking(False)

        # Read from server, send response back to local proxy
        responsedata = bytearray()
        while True:
            # Read from server
            try:
                data = ssl_server.recv(4096)
                if data:
                    responsedata.extend(data)
                else:
                    break  # EOF from server
            except (BlockingIOError, ssl.SSLWantReadError):
                if is_response_complete(responsedata):
                    break
        #return responsedata
    finally:
        ssl_server.close()  # Ensure TLS shutdown (sends close_notify)
        return responsedata

def handle_request(payload):
    auth_key = payload.get('auth')
    if not auth_key or auth_key != SCATTERPROXY_AUTH_KEY:
        raise ErrorUnauthorized('invalid auth key')

    encoded_data = payload.get('data')
    if not encoded_data:
        raise ErrorBadRequest('no data')

    try:
        # Base64 decode
        decoded_data = base64.b64decode(encoded_data)

        # Gzip decompress
        with gzip.GzipFile(fileobj=io.BytesIO(decoded_data), mode='rb') as f:
            decompressed_data = f.read()

    except base64.binascii.Error:
        raise ErrorBadRequest('base64 decode failed')
    except gzip.BadGzipFile:
        raise ErrorBadRequest('bad gzip data')

    responsebytearray = do_proxying_with_socket(payload.get('host'), payload.get('port'), decompressed_data)

    compressed_data = gzip.compress(responsebytearray)
    enc_data = base64.b64encode(compressed_data).decode('utf-8')
    response = {
        "status": "success",
        "data": enc_data
    }
    return response


import http.server

class handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path.endswith('/proxy'):
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)

            try:
                # Parse JSON
                payload = json.loads(post_data)
                response = handle_request(payload)

                # Send response
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode('utf-8'))

            except json.JSONDecodeError:
                self.send_error(400, "Invalid JSON")
            except ErrorBadRequest as br:
                self.send_error(400, str(br))
            except ErrorUnauthorized:
                self.send_error(401, "Unauthorized")
        else:
            self.send_error(404, "Not Found")




if __name__ == "__main__":
    import socketserver
    import argparse


    # Create the argument parser
    parser = argparse.ArgumentParser(description='ScatterProxy Remote Server')

    # Add the -host argument
    parser.add_argument('-host', '--host', type=str, default='0.0.0.0',
                        help='Host address to bind to (default: 0.0.0.0)')

    # Add the -port argument
    parser.add_argument('-port', '--port', type=int, default=10000,
                        help='Port number to listen on (default: 10000)')

    # Parse the arguments
    args = parser.parse_args()

    # Access the values
    host = args.host
    port = args.port

    class IPv6Server(socketserver.TCPServer):
        address_family = socket.AF_INET6

    httpd = IPv6Server((host, port), handler) if ':' in host else socketserver.TCPServer((host, port), handler)
    httpd.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    print(f"Listening on {host}:{port}")
    httpd.serve_forever()
