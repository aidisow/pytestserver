from http.server import HTTPServer, BaseHTTPRequestHandler
import sys

class SimpleHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # 1. Send response status code
        self.send_response(200)

        # 2. Send headers
        self.send_header('Content-type', 'text/html')
        self.end_headers()

        # 3. Write the body of the response
        response_text = "Hello, World! This is your Python web server."
        self.wfile.write(bytes(response_text, "utf8"))

def run(server_class=HTTPServer, handler_class=SimpleHandler, port=8000):
    server_address = ('', port)
    httpd = server_class(server_address, handler_class)
    print(f"Starting server on port {port}...")
    httpd.serve_forever()

if __name__ == "__main__":
    run(port=int(sys.argv[1]))
