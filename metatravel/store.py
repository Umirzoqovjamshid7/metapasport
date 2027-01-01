"""SQLite: navbat va 'qaysi xabar - qaysi qator' bog'lanishi. Bot qayta yonsa ham yo'qolmaydi."""
import json
import sqlite3
import time
from pathlib import Path

_SQL = """
CREATE TABLE IF NOT EXISTS messages(
  chat INTEGER, msg INTEGER, grp TEXT, thread INTEGER, file_id TEXT, is_pdf INTEGER,
  caption TEXT, day TEXT, state TEXT DEFAULT 'pending', result TEXT,
  attempts INTEGER DEFAULT 0, next_try REAL, PRIMARY KEY(chat, msg));
CREATE TABLE IF NOT EXISTS passports(key TEXT PRIMARY KEY, chat INTEGER, grp TEXT, msg INTEGER, name TEXT);
CREATE TABLE IF NOT EXISTS links(chat INTEGER, msg INTEGER, grp TEXT, PRIMARY KEY(chat, msg));
CREATE TABLE IF NOT EXISTS done(chat INTEGER, msg INTEGER, PRIMARY KEY(chat, msg));
CREATE TABLE IF NOT EXISTS filled(chat INTEGER, grp TEXT, field TEXT, value TEXT, PRIMARY KEY(chat, grp, field));
CREATE TABLE IF NOT EXISTS actions(chat INTEGER, msg INTEGER, grp TEXT, text TEXT, kind TEXT, data TEXT,
  PRIMARY KEY(chat, msg));
CREATE TABLE IF NOT EXISTS payments(chat INTEGER, msg INTEGER, idx INTEGER, key TEXT, amount REAL, cur TEXT,
  fix INTEGER DEFAULT 0, void INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS payments_msg ON payments(chat, msg);
CREATE TABLE IF NOT EXISTS last_paid(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SQL)
        # kind: 'passport' = yangi pasport, 'pay' = zaklad topigida to'lov bilan qayta tashlangan pasport
        if "kind" not in {r[1] for r in self._all("PRAGMA table_info(messages)")}:
            self.db.execute("ALTER TABLE messages ADD COLUMN kind TEXT DEFAULT 'passport'")

    def _all(self, q, *a):
        return self.db.execute(q, a).fetchall()

    def enqueue(self, chat, msg, grp, thread, file_id, is_pdf, caption, day, delay=3.0, kind="passport"):
        cur = self.db.execute(
            "INSERT OR IGNORE INTO messages(chat,msg,grp,thread,file_id,is_pdf,caption,day,next_try,kind)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (chat, msg, grp, thread, file_id, is_pdf, caption, day, time.time() + delay, kind))
        if cur.rowcount:  # albom to'liq kelishini kutamiz
            self.db.execute("UPDATE messages SET next_try=? WHERE chat=? AND grp=? AND state='pending'"
                            " AND attempts=0", (time.time() + delay, chat, grp))

    def due(self):
        """Navbati kelgan guruhlar: {(chat, grp): [xabarlar]}"""
        out = {}
        for r in self._all("SELECT * FROM messages WHERE state='pending' AND next_try<=? ORDER BY msg", time.time()):
            out.setdefault((r["chat"], r["grp"]), []).append(r)
        return out

    def set_result(self, chat, msg, rows):
        self.db.execute("UPDATE messages SET result=? WHERE chat=? AND msg=?", (json.dumps(rows), chat, msg))

    def finish(self, chat, msg, state="done"):
        self.db.execute("UPDATE messages SET state=? WHERE chat=? AND msg=?", (state, chat, msg))

    def retry(self, chat, msg, delays) -> bool:
        """False = urinishlar tugadi."""
        n = self._all("SELECT attempts FROM messages WHERE chat=? AND msg=?", chat, msg)[0][0]
        if n >= len(delays):
            self.finish(chat, msg, "failed")
            return False
        self.db.execute("UPDATE messages SET attempts=?, next_try=? WHERE chat=? AND msg=?",
                        (n + 1, time.time() + delays[n], chat, msg))
        return True

    def requeue_failed(self, chat) -> int:
        return self.db.execute("UPDATE messages SET state='pending', attempts=0, next_try=? "
                               "WHERE state='failed' AND chat=?", (time.time(), chat)).rowcount

    def group_results(self, chat, grp):
        """Albomning o'qib bo'lingan barcha xabarlari (yozilganlari ham)."""
        return self._all("SELECT msg, result FROM messages WHERE chat=? AND grp=? AND result IS NOT NULL "
                         "ORDER BY msg", chat, grp)

    def captions(self, chat, grp) -> list[str]:
        rows = self._all("SELECT caption FROM messages WHERE chat=? AND grp=? AND caption<>'' ORDER BY msg", chat, grp)
        return list(dict.fromkeys(r[0] for r in rows))

    def set_caption(self, chat, msg, caption):
        """Izoh tahrirlandi. Kuzatilayotgan xabar bo'lsa grp qaytadi."""
        r = self._all("SELECT grp, caption FROM messages WHERE chat=? AND msg=?", chat, msg)
        if not r or r[0]["caption"] == caption:
            return None
        self.db.execute("UPDATE messages SET caption=? WHERE chat=? AND msg=?", (caption, chat, msg))
        return r[0]["grp"]

    def message(self, chat, msg):
        r = self._all("SELECT * FROM messages WHERE chat=? AND msg=?", chat, msg)
        return r[0] if r else None

    def reopen(self, chat, grp):
        """Zaklad izohi edit qilindi: navbatchi qayta hisoblaydi (eski summa ayiriladi, ikki marta yozilmaydi)."""
        self.db.execute("UPDATE messages SET state='pending', attempts=0, next_try=? WHERE chat=? AND grp=? "
                        "AND state='done' AND result IS NOT NULL", (time.time(), chat, grp))

    def add_passport(self, key, chat, grp, msg, name):
        self.db.execute("INSERT OR IGNORE INTO passports VALUES(?,?,?,?,?)", (key, chat, grp, msg, name))

    def passports(self, chat, grp):
        return self._all("SELECT * FROM passports WHERE chat=? AND grp=? ORDER BY rowid", chat, grp)

    def passport(self, key):
        r = self._all("SELECT * FROM passports WHERE key=?", key)
        return r[0] if r else None

    def all_passports(self, chat):
        """Guruhdagi barcha yozilgan pasportlar, eng yangisi oxirida."""
        return self._all("SELECT * FROM passports WHERE chat=? ORDER BY rowid", chat)

    def link(self, chat, msg, grp):
        """Botning o'z javobiga ham reply qilish mumkin."""
        self.db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?)", (chat, msg, grp))

    def group_of(self, chat, msg):
        r = self._all("SELECT grp FROM messages WHERE chat=? AND msg=? UNION "
                      "SELECT grp FROM links WHERE chat=? AND msg=?", chat, msg, chat, msg)
        return r[0][0] if r else None

    def day_of(self, chat, grp) -> str:
        """Pasport guruhga tashlangan sana: shu sanadagi varaqqa yoziladi."""
        r = self._all("SELECT day FROM messages WHERE chat=? AND grp=? ORDER BY msg LIMIT 1", chat, grp)
        return r[0][0] if r else ""

    def is_pending(self, chat, grp) -> bool:
        return bool(self._all("SELECT 1 FROM messages WHERE chat=? AND grp=? AND state='pending'", chat, grp))

    def is_done(self, chat, msg) -> bool:
        return bool(self._all("SELECT 1 FROM done WHERE chat=? AND msg=?", chat, msg))

    def filled(self, chat, grp) -> dict:
        """Keyin reply bilan to'ldirilgan maydonlar (operator, narx, ...)."""
        return {r["field"]: json.loads(r["value"])
                for r in self._all("SELECT field, value FROM filled WHERE chat=? AND grp=?", chat, grp)}

    def set_filled(self, chat, grp, fields: dict):
        self.db.executemany("INSERT OR REPLACE INTO filled VALUES(?,?,?,?)",
                            [(chat, grp, f, json.dumps(v)) for f, v in fields.items()])

    def mark_done(self, chat, msg):
        self.db.execute("INSERT OR IGNORE INTO done VALUES(?,?)", (chat, msg))

    def unfill(self, chat, grp, field):
        self.db.execute("DELETE FROM filled WHERE chat=? AND grp=? AND field=?", (chat, grp, field))

    # -- xabar nima qilgani: edit qilinganda shuni bekor qilib, yangisi yoziladi
    def action(self, chat, msg):
        r = self._all("SELECT * FROM actions WHERE chat=? AND msg=?", chat, msg)
        return r[0] if r else None

    def set_action(self, chat, msg, grp, text, kind, data=None):
        self.db.execute("INSERT OR REPLACE INTO actions VALUES(?,?,?,?,?,?)",
                        (chat, msg, grp, text, kind, json.dumps(data)))
        self.mark_done(chat, msg)

    def forget_action(self, chat, msg):
        self.db.execute("DELETE FROM actions WHERE chat=? AND msg=?", (chat, msg))
        self.db.execute("DELETE FROM done WHERE chat=? AND msg=?", (chat, msg))

    # -- to'lovlar: qaysi xabar kimga qancha yozgan
    def payments(self, chat, msg, idx=None):
        return [r for r in self._all("SELECT * FROM payments WHERE chat=? AND msg=? ORDER BY rowid", chat, msg)
                if idx is None or r["idx"] == idx]

    def last_paid(self, keys) -> dict:
        """Bot 'Pul tashladi' katagiga oxirgi yozgan qiymat."""
        rows = [r for k in keys for r in self._all("SELECT * FROM last_paid WHERE key=?", k)]
        return {r["key"]: json.loads(r["value"]) for r in rows}

    def record_pay(self, chat, msg, idx, res, over, fix):
        """res: Sheet.pay natijasi. over: eski summalar bosib yozildi (tuzat), ularni endi ayirib bo'lmaydi."""
        last = self.last_paid([r[0] for r in res])
        self.db.execute("BEGIN")
        try:
            self.db.execute("DELETE FROM payments WHERE chat=? AND msg=? AND idx=?", (chat, msg, idx))
            for key, new, m, old in res:
                if (over and m) or (key in last and last[key] != old):  # tuzat yoki qo'lda o'zgartirilgan
                    self.db.execute("UPDATE payments SET void=1 WHERE key=?", (key,))
                if m:
                    self.db.execute("INSERT INTO payments VALUES(?,?,?,?,?,?,?,0)",
                                    (chat, msg, idx, key, m.amount, m.cur, int(fix)))
                self.db.execute("INSERT OR REPLACE INTO last_paid VALUES(?,?)", (key, json.dumps(new)))
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
