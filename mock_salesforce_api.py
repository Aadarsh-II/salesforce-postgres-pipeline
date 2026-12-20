"""
Mock Salesforce REST API Server
Simulates standard Salesforce REST endpoints for local testing:
- POST /services/oauth2/token
- GET /services/data/v{version}/query?q=...
- POST /services/data/v{version}/sobjects/{SObjectName}
- GET /services/data/v{version}/sobjects/{SObjectName}/{Id}
"""

from seed_data import generate_crm_data, mock_id
import csv
import io
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import os

PORT = int(os.environ.get("MOCK_PORT", 8001))
DATA_FILE = os.path.join(os.path.dirname(__file__), "salesforce_mock_data.json")

# In-memory storage for Mock Bulk API 2.0 Jobs
mock_bulk_jobs = {}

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

        if self.path == "/mock/seed":
            data = generate_crm_data()
            # Regeneration reuses IDs. Give the replacement snapshot a fresh version.
            now = datetime.now(timezone.utc).isoformat()
            for rows in data.values():
                for row in rows:
                    row["LastModifiedDate"] = now
            save_data(data)
            self._send_json(200, {"success": True, "message": "Mock data regenerated.",
                                  "accounts_count": len(data["Account"]), "contacts_count": len(data["Contact"]),
                                  "opportunities_count": len(data["Opportunity"])})
            return
        if self.path == "/mock/mutate":
            data = load_data()
            if not data["Account"]:
                self._send_json(400, {"error": "Seed data first"})
                return
            account = data["Account"][0]
            old = account.get("AnnualRevenue") or 0
            new = round(old * 1.15 + 500000, 2)
            account["AnnualRevenue"] = new
            account["LastModifiedDate"] = datetime.now(timezone.utc).isoformat()
            save_data(data)
            self._send_json(200, {"success": True, "message": "Mock revenue changed. Run a sync to see the audit.",
                                  "old_value": old, "new_value": new, "record_name": account["Name"],
                                  "record_id": account["Id"], "field": "AnnualRevenue"})
            return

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

        collection = re.fullmatch(r"/services/data/[^/]+/composite/sobjects/(Account|Contact|Opportunity)", self.path)
        if collection:
            body = json.loads(post_body)
            rows = {r["Id"]: r for r in load_data()[collection[1]]}
            self._send_json(200, [
                {field: rows[k].get(field) for field in body["fields"]} if k in rows else None
                for k in body["ids"]
            ])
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
            new_id = body_data.pop("Id", None) or mock_id(obj_name, len(crm_data[obj_name])+1)
            if not isinstance(new_id, str) or len(new_id) != 18 or any(r["Id"] == new_id for r in crm_data[obj_name]):
                self._send_json(400, {"error": "Expected a unique 18-character ID"})
                return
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

        # 3. Bulk API 2.0 Create Query Job: POST /services/data/vXX.X/jobs/query
        if "/services/data/" in self.path and self.path.endswith("/jobs/query"):
            try:
                body_data = json.loads(post_body) if post_body else {}
            except Exception:
                self._send_json(400, [{"message": "Invalid JSON", "errorCode": "JSON_PARSER_ERROR"}])
                return

            soql = body_data.get("query", "")
            from_match = re.search(r"\bFROM\s+([A-Za-z0-9_]+)", soql, re.IGNORECASE)
            obj_name = from_match.group(1) if from_match else "Account"

            fields = []
            select_match = re.search(r"SELECT\s+(.*?)\s+FROM", soql, re.IGNORECASE)
            if select_match:
                fields = [f.strip() for f in select_match.group(1).split(",") if f.strip()]

            job_id = f"7505j00000Mock{len(mock_bulk_jobs)+1:04d}{int(datetime.now(timezone.utc).timestamp())%10000:04d}AAA"
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

            job_record = {
                "id": job_id,
                "operation": "query",
                "object": obj_name,
                "createdDate": now_iso,
                "state": "JobComplete",
                "concurrencyMode": "Parallel",
                "contentType": "CSV",
                "apiVersion": 59.0,
                "lineEnding": "LF",
                "columnDelimiter": "COMMA",
                "query": soql,
                "fields": fields
            }
            mock_bulk_jobs[job_id] = job_record
            self._send_json(200, job_record)
            return

        self._send_json(404, [{"message": "Resource not found", "errorCode": "NOT_FOUND"}])

    def do_GET(self):
        # 1. Health check
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "service": "Mock Salesforce REST API"})
            return

        url = urllib.parse.urlparse(self.path)
        feed = re.fullmatch(r"/services/data/[^/]+/sobjects/(Account|Contact|Opportunity)/(updated|deleted)/", url.path)
        if feed:
            data = load_data()
            params = urllib.parse.parse_qs(url.query)
            start, end = (datetime.fromisoformat(params[k][0]) for k in ("start", "end"))
            result = {"latestDateCovered": end.isoformat()}
            if feed[2] == "updated":
                result["ids"] = [r["Id"] for r in data[feed[1]]
                                 if start <= datetime.fromisoformat(r["LastModifiedDate"]) <= end]
            else:
                result["earliestDateAvailable"] = (end - timedelta(days=15)).isoformat()
                result["deletedRecords"] = [
                    r for r in data.get("_deleted", {}).get(feed[1], [])
                    if start <= datetime.fromisoformat(r["deletedDate"]) <= end
                ]
            self._send_json(200, result)
            return

        # 2. SOQL Query endpoint: GET /services/data/vXX.X/query?q=...
        if "/services/data/" in self.path and "/jobs/query" not in self.path and "/query" in self.path:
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

        # 4. Bulk API 2.0 Get Query Results: GET /services/data/vXX.X/jobs/query/{jobId}/results
        bulk_results_match = re.search(r"/services/data/v[\d\.]+/jobs/query/([A-Za-z0-9_]+)/results", self.path)
        if bulk_results_match:
            job_id = bulk_results_match.group(1)
            job = mock_bulk_jobs.get(job_id)
            if not job:
                self._send_json(404, [{"message": f"Job {job_id} not found", "errorCode": "NOT_FOUND"}])
                return

            crm_data = load_data()
            records = crm_data.get(job["object"], [])
            fields = job.get("fields") or []
            if not fields and records:
                fields = [k for k in records[0].keys() if k != "attributes"]

            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            start = int(params.get("locator", ["0"])[0])
            end = start + int(params.get("maxRecords", ["50000"])[0])
            locator = str(end) if end < len(records) else "null"
            records = records[start:end]
            # Generate standard RFC 4180 CSV
            output = io.StringIO()
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(fields)
            for rec in records:
                row = [rec.get(f, "") for f in fields]
                writer.writerow(row)

            csv_data = output.getvalue().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(csv_data)))
            self.send_header("Sforce-Locator", locator)
            self.send_header("Sforce-NumberOfRecords", str(len(records)))
            self.end_headers()
            self.wfile.write(csv_data)
            return

        # 5. Bulk API 2.0 Get Job Status: GET /services/data/vXX.X/jobs/query/{jobId}
        bulk_status_match = re.search(r"/services/data/v[\d\.]+/jobs/query/([A-Za-z0-9_]+)$", self.path)
        if bulk_status_match:
            job_id = bulk_status_match.group(1)
            job = mock_bulk_jobs.get(job_id)
            if not job:
                self._send_json(404, [{"message": f"Job {job_id} not found", "errorCode": "NOT_FOUND"}])
                return

            crm_data = load_data()
            records = crm_data.get(job["object"], [])
            status_resp = {
                **job,
                "numberRecordsProcessed": len(records),
                "retries": 0,
                "totalProcessingTime": 25
            }
            self._send_json(200, status_resp)
            return

        self._send_json(404, [{"message": "Resource not found", "errorCode": "NOT_FOUND"}])

    def do_DELETE(self):
        row = re.fullmatch(r"/services/data/[^/]+/sobjects/(Account|Contact|Opportunity)/([a-zA-Z0-9]{18})", self.path)
        if row:
            data = load_data()
            for record in data[row[1]]:
                if record["Id"] == row[2]:
                    data[row[1]].remove(record)
                    log = data.setdefault("_deleted", {}).setdefault(row[1], [])
                    log.append({"id": row[2], "deletedDate": datetime.now(timezone.utc).isoformat()})
                    save_data(data)
                    self.send_response(204)
                    self.end_headers()
                    return
            self._send_json(404, {"error": "Unknown record"})
            return
        # Bulk API 2.0 Delete/Abort Job: DELETE /services/data/vXX.X/jobs/query/{jobId}
        bulk_del_match = re.search(r"/services/data/v[\d\.]+/jobs/query/([A-Za-z0-9_]+)$", self.path)
        if bulk_del_match:
            job_id = bulk_del_match.group(1)
            mock_bulk_jobs.pop(job_id, None)
            self.send_response(204)
            self.end_headers()
            return

        self._send_json(404, [{"message": "Resource not found", "errorCode": "NOT_FOUND"}])

HOST = os.environ.get("MOCK_HOST", "127.0.0.1")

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
