import json
from sqlalchemy import text

def log(conn, actor: str, action: str, entity: str, entity_id, old=None, new=None):
    conn.execute(
        text("""INSERT INTO audit_logs (actor, action, entity, entity_id, old_value, new_value)
                VALUES (:a, :ac, :e, :eid, CAST(:o AS jsonb), CAST(:n AS jsonb))"""),
        {"a": actor, "ac": action, "e": entity, "eid": str(entity_id),
         "o": json.dumps(old) if old is not None else None,
         "n": json.dumps(new) if new is not None else None},
    )
