"""Storage abstraction: DynamoDB in AWS, SQLite locally (same interface).

Single-table design (DynamoDB): pk = collection ("report"/"checkin"/
"assessment"), sk = id. Locally the same shape lives in one SQLite table.
Set USE_DYNAMODB=true + DYNAMODB_TABLE to switch — no code change.
"""
from __future__ import annotations
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class LocalStore:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS items "
            "(collection TEXT, id TEXT, created_at TEXT, payload TEXT, PRIMARY KEY(collection, id))")
        self._db.commit()

    def put(self, collection, payload):
        item = {**payload, "id": payload.get("id") or uuid.uuid4().hex[:12],
                "created_at": payload.get("created_at") or _now()}
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?)",
                             (collection, item["id"], item["created_at"], json.dumps(item)))
            self._db.commit()
        return item

    def list(self, collection, limit=200):
        rows = self._db.execute(
            "SELECT payload FROM items WHERE collection=? ORDER BY created_at DESC LIMIT ?",
            (collection, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def get(self, collection, item_id):
        row = self._db.execute("SELECT payload FROM items WHERE collection=? AND id=?",
                               (collection, item_id)).fetchone()
        return json.loads(row[0]) if row else None

    def delete(self, collection, item_id):
        with self._lock:
            cur = self._db.execute("DELETE FROM items WHERE collection=? AND id=?",
                                   (collection, item_id))
            self._db.commit()
        return cur.rowcount > 0


class DynamoStore:
    """Genuine AWS path — used when deployed with USE_DYNAMODB=true."""

    def __init__(self, table_name):
        import boto3  # imported lazily so local dev needs no AWS SDK
        self._table = boto3.resource("dynamodb").Table(table_name)

    def put(self, collection, payload):
        item = {**payload, "id": payload.get("id") or uuid.uuid4().hex[:12],
                "created_at": payload.get("created_at") or _now()}
        self._table.put_item(Item={"pk": collection, "sk": item["id"],
                                   "payload": json.dumps(item)})
        return item

    def list(self, collection, limit=200):
        from boto3.dynamodb.conditions import Key
        resp = self._table.query(KeyConditionExpression=Key("pk").eq(collection), Limit=limit)
        items = [json.loads(i["payload"]) for i in resp.get("Items", [])]
        return sorted(items, key=lambda x: x["created_at"], reverse=True)

    def get(self, collection, item_id):
        resp = self._table.get_item(Key={"pk": collection, "sk": item_id})
        return json.loads(resp["Item"]["payload"]) if "Item" in resp else None

    def delete(self, collection, item_id):
        self._table.delete_item(Key={"pk": collection, "sk": item_id})
        return True


def make_store():
    if os.getenv("USE_DYNAMODB", "").lower() == "true":
        return DynamoStore(os.environ["DYNAMODB_TABLE"])
    path = os.getenv("LOCAL_DB_PATH", os.path.join(os.path.dirname(__file__), "..", "wintershield.db"))
    return LocalStore(path)
