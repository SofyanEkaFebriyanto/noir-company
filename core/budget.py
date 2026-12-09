"""Budget hard-stop per agent dan global. Reset 07:00 WIB."""
from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7), "WIB")


def budget_day(now=None, reset_hour_wib=7):
    """Tanggal hari budget (WIB). Sebelum jam reset = hari sebelumnya."""
    if now is None:
        now = datetime.now(timezone.utc)
    local = now.astimezone(WIB)
    if local.hour < reset_hour_wib:
        local = local - timedelta(days=1)
    return local.strftime("%Y-%m-%d")


def _ensure_row(conn, agent_id, day):
    conn.execute(
        "INSERT OR IGNORE INTO budget(agent_id, day) VALUES(?,?)",
        (agent_id, day))


def try_consume_llm(conn, agent_id, cfg, now=None):
    """Potong 1 panggilan LLM bila jatah agent dan global masih ada."""
    day = budget_day(now, cfg.get("reset_hour_wib", 7))
    conn.execute("BEGIN IMMEDIATE")
    try:
        _ensure_row(conn, agent_id, day)
        row = conn.execute(
            "SELECT llm_calls, top_up FROM budget "
            "WHERE agent_id=? AND day=?", (agent_id, day)).fetchone()
        cap_agent = cfg["llm_calls_per_agent_day"] + row["top_up"]
        total = conn.execute(
            "SELECT COALESCE(SUM(llm_calls),0) AS s FROM budget WHERE day=?",
            (day,)).fetchone()["s"]
        if row["llm_calls"] >= cap_agent or \
                total >= cfg["global_llm_calls_day"]:
            conn.commit()
            return False
        conn.execute(
            "UPDATE budget SET llm_calls=llm_calls+1 "
            "WHERE agent_id=? AND day=?", (agent_id, day))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def try_consume_message(conn, agent_id, cfg, now=None):
    """Potong 1 pesan terkirim bila jatah agent masih ada."""
    day = budget_day(now, cfg.get("reset_hour_wib", 7))
    conn.execute("BEGIN IMMEDIATE")
    try:
        _ensure_row(conn, agent_id, day)
        row = conn.execute(
            "SELECT messages_sent FROM budget WHERE agent_id=? AND day=?",
            (agent_id, day)).fetchone()
        if row["messages_sent"] >= cfg["messages_per_agent_day"]:
            conn.commit()
            return False
        conn.execute(
            "UPDATE budget SET messages_sent=messages_sent+1 "
            "WHERE agent_id=? AND day=?", (agent_id, day))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def remaining(conn, agent_id, cfg, now=None):
    day = budget_day(now, cfg.get("reset_hour_wib", 7))
    _ensure_row(conn, agent_id, day)
    conn.commit()
    row = conn.execute(
        "SELECT llm_calls, messages_sent, top_up FROM budget "
        "WHERE agent_id=? AND day=?", (agent_id, day)).fetchone()
    total = conn.execute(
        "SELECT COALESCE(SUM(llm_calls),0) AS s FROM budget WHERE day=?",
        (day,)).fetchone()["s"]
    return {
        "day": day,
        "llm_calls": max(0, cfg["llm_calls_per_agent_day"]
                         + row["top_up"] - row["llm_calls"]),
        "messages": max(0, cfg["messages_per_agent_day"]
                        - row["messages_sent"]),
        "global_llm_calls": max(0, cfg["global_llm_calls_day"] - total),
    }


def top_up(conn, agent_id, extra_llm, now=None, reset_hour_wib=7):
    """Bos menambah jatah panggilan LLM agent untuk hari budget ini."""
    day = budget_day(now, reset_hour_wib)
    _ensure_row(conn, agent_id, day)
    conn.execute(
        "UPDATE budget SET top_up=top_up+? WHERE agent_id=? AND day=?",
        (extra_llm, agent_id, day))
    conn.commit()


def refund_llm(conn, agent_id, cfg, now=None, day=None):
    """Kembalikan 1 reservasi panggilan LLM (lane gagal, tidak terpakai).

    day = hari budget saat reservasi dibuat, supaya refund yang menyeberang
    batas 07:00 WIB tidak mengurangi hitungan hari baru.
    """
    if day is None:
        day = budget_day(now, cfg.get("reset_hour_wib", 7))
    conn.execute(
        "UPDATE budget SET llm_calls=MAX(0, llm_calls-1) "
        "WHERE agent_id=? AND day=?", (agent_id, day))
    conn.commit()


def refund_message(conn, agent_id, cfg, now=None):
    """Kembalikan 1 jatah pesan (kirim gagal, misalnya thread tertutup)."""
    day = budget_day(now, cfg.get("reset_hour_wib", 7))
    conn.execute(
        "UPDATE budget SET messages_sent=MAX(0, messages_sent-1) "
        "WHERE agent_id=? AND day=?", (agent_id, day))
    conn.commit()
