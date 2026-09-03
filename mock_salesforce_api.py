"""
Mock Salesforce REST API Server
Simulates standard Salesforce REST endpoints for local testing:
- POST /services/oauth2/token
- GET /services/data/v{version}/query?q=...
- POST /services/data/v{version}/sobjects/{SObjectName}
- GET /services/data/v{version}/sobjects/{SObjectName}/{Id}
"""

import json
import re
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import os

PORT = int(os.environ.get("MOCK_PORT", 8001))
DATA_FILE = os.path.join(os.path.dirname(__file__), "salesforce_mock_data.json")

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "Account": [],
        "Contact": [],
        "Opportunity": [],
        "Lead": []
    }

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

class MockSalesforceHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Override to keep terminal output clean, or print cleanly
        print(f"[MockSalesforce] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    def _send_json(self, status_code, data):
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        post_body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else ""

        # 1. OAuth2 Token endpoint (Password and JWT Bearer flow)
        if self.path.startswith("/services/oauth2/token"):
            auth_response = {
                "access_token": "00D5j00000MockToken!AR8AQMOCK_ACCESS_KEY_EXAMPLE_FOR_DEVELOPMENT",
                "instance_url": f"http://127.0.0.1:{PORT}",
                "id": "https://login.salesforce.com/id/00D5j00000MockOrg/0055j00000MockUser",
                "token_type": "Bearer",
                "issued_at": str(int(datetime.now(timezone.utc).timestamp())),
                "signature": "mock_signature_salesforce_integration"
            }
            self._send_json(200, auth_response)
            return

        # 2. SObject create endpoint: POST /services/data/vXX.X/sobjects/{Object}
        sobject_match = re.match(r"^/services/data/v[\d\.]+/sobjects/([A-Za-z0-9_]+)$", self.path)
        if sobject_match:
            obj_name = sobject_match.group(1)
            try:
                body_data = json.loads(post_body) if post_body else {}
            except Exception:
                self._send_json(400, [{"message": "Invalid JSON", "errorCode": "JSON_PARSER_ERROR"}])
                return

            crm_data = load_data()
            if obj_name not in crm_data:
                crm_data[obj_name] = []

            # Generate Salesforce-like 18-char ID
            new_id = body_data.get("Id") or f"00{len(crm_data[obj_name])+1:03d}00000{abs(hash(body_data.get('Name', '')))%100000000:08d}AAA"
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

            record = {
                "attributes": {
                    "type": obj_name,
                    "url": f"/services/data/v59.0/sobjects/{obj_name}/{new_id}"
                },
                "Id": new_id,
                "CreatedDate": now_iso,
                "LastModifiedDate": now_iso,
                **body_data
            }
            crm_data[obj_name].append(record)
            save_data(crm_data)

            self._send_json(201, {"id": new_id, "success": True, "errors": []})
            return

        self._send_json(404, [{"message": "Resource not found", "errorCode": "NOT_FOUND"}])

    def do_GET(self):
        # 1. Health check
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "service": "Mock Salesforce REST API"})
            return

        # 2. SOQL Query endpoint: GET /services/data/vXX.X/query?q=...
        if "/services/data/" in self.path and "/query" in self.path:
            parsed = urllib.parse.urlparse(self.path)
            query_params = urllib.parse.parse_qs(parsed.query)

            # Check for nextRecordsUrl pagination (e.g. /services/data/v59.0/query/Account-offset-10)
            offset = 0
            limit = 200
            offset_match = re.search(r"/query/([A-Za-z0-9_]+)-offset-(\d+)", parsed.path)

            crm_data = load_data()

            if offset_match:
                obj_name = offset_match.group(1)
                offset = int(offset_match.group(2))
                raw_records = crm_data.get(obj_name, [])
            else:
                soql = query_params.get("q", [""])[0]
                if not soql:
                    self._send_json(400, [{"message": "No query provided", "errorCode": "MALFORMED_QUERY"}])
                    return

                # Parse table name from SOQL: SELECT ... FROM SObjectName ...
                from_match = re.search(r"\bFROM\s+([A-Za-z0-9_]+)", soql, re.IGNORECASE)
                if not from_match:
                    self._send_json(400, [{"message": "Could not parse FROM clause", "errorCode": "MALFORMED_QUERY"}])
                    return

                obj_name = from_match.group(1)
                raw_records = crm_data.get(obj_name, [])

            total_size = len(raw_records)
            page_records = raw_records[offset:offset + limit]
            done = (offset + limit) >= total_size

            response = {
                "totalSize": total_size,
                "done": done,
                "records": page_records
            }

            if not done:
                response["nextRecordsUrl"] = f"/services/data/v59.0/query/{obj_name}-offset-{offset + limit}"

            self._send_json(200, response)
            return

        # 3. SObject get endpoint
        sobject_get_match = re.match(r"^/services/data/v[\d\.]+/sobjects/([A-Za-z0-9_]+)/([A-Za-z0-9]+)$", self.path)
        if sobject_get_match:
            obj_name = sobject_get_match.group(1)
            record_id = sobject_get_match.group(2)
            crm_data = load_data()
            for rec in crm_data.get(obj_name, []):
                if rec.get("Id") == record_id:
                    self._send_json(200, rec)
                    return
            self._send_json(404, [{"message": f"Provided id {record_id} does not exist", "errorCode": "NOT_FOUND"}])
            return

        self._send_json(404, [{"message": "Resource not found", "errorCode": "NOT_FOUND"}])

HOST = os.environ.get("MOCK_HOST", "0.0.0.0")

def run_server(port=PORT, host=HOST):
    server_address = (host, port)
    httpd = HTTPServer(server_address, MockSalesforceHandler)
    print(f"Mock Salesforce REST API server running on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()

if __name__ == "__main__":
    run_server()
