"""DynamoDB erisim katmani. Tek tablo tasarimi (pk / sk).

pk                 sk                          icerik
ANNOUNCEMENT       <iso zaman>#<id>            text
EXAM               <YYYY-MM-DD>#<id>           course
NOTE#<user_id>     <iso zaman>#<id>            text
REMINDER           <due iso>#<id>              chat_id, text
STAT               <komut>                     count (atomik sayac)
"""
import os
import uuid
from datetime import datetime, timezone


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _id():
    return uuid.uuid4().hex[:8]


class DynamoStore:
    def __init__(self, table=None):
        if table is None:
            import boto3  # Lambda ortaminda hazir gelir

            table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
        self.t = table

    # --- yardimcilar ---
    def _query(self, pk, limit=None, ascending=True, sk_lte=None, sk_gte=None):
        from boto3.dynamodb.conditions import Key

        cond = Key("pk").eq(pk)
        if sk_lte is not None:
            cond = cond & Key("sk").lte(sk_lte)
        elif sk_gte is not None:
            cond = cond & Key("sk").gte(sk_gte)
        kwargs = {"KeyConditionExpression": cond, "ScanIndexForward": ascending}
        if limit:
            kwargs["Limit"] = limit
        return self.t.query(**kwargs).get("Items", [])

    # --- duyurular ---
    def add_announcement(self, text):
        self.t.put_item(Item={"pk": "ANNOUNCEMENT", "sk": f"{_now_iso()}#{_id()}", "text": text})

    def latest_announcements(self, n=5):
        return self._query("ANNOUNCEMENT", limit=n, ascending=False)

    # --- sinavlar ---
    def add_exam(self, date_str, course):
        self.t.put_item(Item={"pk": "EXAM", "sk": f"{date_str}#{_id()}", "course": course})

    def upcoming_exams(self, today_str):
        return self._query("EXAM", sk_gte=today_str)

    # --- kisisel notlar ---
    def add_note(self, user_id, text):
        self.t.put_item(Item={"pk": f"NOTE#{user_id}", "sk": f"{_now_iso()}#{_id()}", "text": text})

    def list_notes(self, user_id, n=10):
        return self._query(f"NOTE#{user_id}", limit=n, ascending=False)

    def clear_notes(self, user_id):
        items = self._query(f"NOTE#{user_id}")
        with self.t.batch_writer() as bw:
            for it in items:
                bw.delete_item(Key={"pk": it["pk"], "sk": it["sk"]})
        return len(items)

    # --- hatirlaticilar ---
    def add_reminder(self, due_iso, chat_id, text):
        self.t.put_item(
            Item={"pk": "REMINDER", "sk": f"{due_iso}#{_id()}", "chat_id": int(chat_id), "text": text}
        )

    def due_reminders(self, now_iso):
        return self._query("REMINDER", sk_lte=now_iso + "#~")

    def delete_reminder(self, item):
        self.t.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})

    # --- ders programi ---
    def add_class(self, day, hhmm, course, room=""):
        self.t.put_item(
            Item={"pk": "CLASS", "sk": f"{day}#{hhmm}#{_id()}", "course": course, "room": room}
        )

    def list_classes(self, day=None):
        from boto3.dynamodb.conditions import Key

        if day is None:
            return self._query("CLASS")
        resp = self.t.query(
            KeyConditionExpression=Key("pk").eq("CLASS") & Key("sk").begins_with(f"{day}#")
        )
        return resp.get("Items", [])

    def clear_classes(self):
        items = self._query("CLASS")
        with self.t.batch_writer() as bw:
            for it in items:
                bw.delete_item(Key={"pk": it["pk"], "sk": it["sk"]})
        return len(items)

    # --- sabah ozeti aboneleri ---
    def add_subscriber(self, chat_id, city):
        self.t.put_item(Item={"pk": "SUBSCRIBER", "sk": str(chat_id), "city": city})

    def remove_subscriber(self, chat_id):
        resp = self.t.delete_item(
            Key={"pk": "SUBSCRIBER", "sk": str(chat_id)}, ReturnValues="ALL_OLD"
        )
        return "Attributes" in resp

    def list_subscribers(self):
        return self._query("SUBSCRIBER")

    # --- istatistik ---
    def incr_stat(self, command):
        self.t.update_item(
            Key={"pk": "STAT", "sk": command},
            UpdateExpression="ADD #c :one",
            ExpressionAttributeNames={"#c": "count"},
            ExpressionAttributeValues={":one": 1},
        )

    def stats(self):
        return {it["sk"]: int(it["count"]) for it in self._query("STAT")}
