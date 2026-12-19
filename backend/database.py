"""Persistence layer behind a StorageRepository interface (SQLite for local/tests, Firestore for Cloud Run)."""
import json
import os
import sqlite3
import time
from abc import ABC, abstractmethod
from typing import Any
import config

DEFAULT_SETTINGS: dict[str, Any] = {
    "default_lang": "hinglish",
    "default_difficulty": "beginner",
    "retain_transcripts": True,
    "retention_days": 30,
}


class StorageRepository(ABC):
    """Abstract persistence interface for sessions, challenges, and user settings."""

    @abstractmethod
    def ping(self) -> bool: ...

    @abstractmethod
    def save_session(self, session: dict[str, Any]) -> None: ...

    @abstractmethod
    def get_session(self, sid: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_sessions(self, uid: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...

    @abstractmethod
    def update_session_analysis(
        self, sid: str, analysis: dict[str, Any] | None, status: str, clear_transcript: bool = False
    ) -> None: ...

    @abstractmethod
    def update_session_status(self, sid: str, status: str) -> None: ...

    @abstractmethod
    def create_challenge(self, challenge: dict[str, Any]) -> None: ...

    @abstractmethod
    def get_challenge(self, code: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_challenges_by_creator(self, uid: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def list_challenge_sessions(self, code: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def delete_challenge(self, code: str) -> bool: ...

    @abstractmethod
    def get_settings(self, uid: str) -> dict[str, Any]: ...

    @abstractmethod
    def save_settings(self, uid: str, settings: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    def delete_user_data(self, uid: str) -> dict[str, int]: ...

    @abstractmethod
    def delete_sessions(self, uid: str | None = None) -> int: ...

    @abstractmethod
    def save_custom_scenario(self, scenario: dict[str, Any]) -> None: ...

    @abstractmethod
    def get_custom_scenario(self, scenario_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def create_user(self, user: dict[str, Any]) -> None: ...

    @abstractmethod
    def get_user_by_email(self, email: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def get_user_by_id(self, uid: str) -> dict[str, Any] | None: ...


class SQLiteRepository(StorageRepository):
    """SQLite storage backend for local development and automated offline tests."""

    def __init__(self, db_path_getter=None):
        self._db_path_getter = db_path_getter or (lambda: os.getenv("DB_PATH", config.DB_PATH))

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path_getter())
        conn.row_factory = sqlite3.Row
        conn.execute(
            "create table if not exists sessions("
            "id text primary key, created real, scenario text, lang text, difficulty text, "
            "duration real, transcript text, analysis text)"
        )
        conn.execute(
            "create table if not exists challenges("
            "code text primary key, key text, scenario text, lang text, difficulty text, "
            "creator text, created real)"
        )
        conn.execute(
            "create table if not exists settings("
            "uid text primary key, default_lang text, default_difficulty text, "
            "retain_transcripts integer default 1, retention_days integer default 30, updated real)"
        )
        conn.execute(
            "create table if not exists custom_scenarios("
            "id text primary key, uid text, created real, category text, name text, blurb text, "
            "caller_name text, caller_org text, persona text, context text, tactics text, paths text, red_flags text)"
        )
        for col in ("voice text",):
            try:
                conn.execute("alter table custom_scenarios add column " + col)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            "create table if not exists users("
            "id text primary key, name text, email text unique, password_hash text, created real)"
        )
        for col in ("challenge text", "player text", "share integer default 0", "uid text", "analysis_status text default 'pending'", "scenario_name text"):
            try:
                conn.execute("alter table sessions add column " + col)
            except sqlite3.OperationalError:
                pass
        for col in ("creator_uid text", "expires_at real"):
            try:
                conn.execute("alter table challenges add column " + col)
            except sqlite3.OperationalError:
                pass
        return conn

    def ping(self) -> bool:
        with self.connect() as conn:
            conn.execute("select 1").fetchone()
        return True

    def save_session(self, session: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "insert into sessions(id,created,scenario,scenario_name,lang,difficulty,duration,transcript,analysis,challenge,player,share,uid,analysis_status) "
                "values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    session["id"],
                    session["created"],
                    session["scenario"],
                    session.get("scenario_name"),
                    session["lang"],
                    session["difficulty"],
                    session["duration"],
                    json.dumps(session.get("transcript", [])),
                    json.dumps(session["analysis"]) if session.get("analysis") is not None else None,
                    session.get("challenge"),
                    session.get("player"),
                    1 if session.get("share") else 0,
                    session.get("uid"),
                    session.get("analysis_status", "pending"),
                ),
            )

    def _row_to_session(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["transcript"] = json.loads(d["transcript"]) if d.get("transcript") else []
        d["analysis"] = json.loads(d["analysis"]) if d.get("analysis") else None
        d["share"] = bool(d.get("share"))
        d["analysis_status"] = d.get("analysis_status") or ("completed" if d["analysis"] else "pending")
        return d

    def get_session(self, sid: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("select * from sessions where id=?", (sid,)).fetchone()
        return self._row_to_session(row) if row else None

    def list_sessions(self, uid: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if uid:
                rows = conn.execute(
                    "select * from sessions where uid=? order by created desc limit ?", (uid, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "select * from sessions order by created desc limit ?", (limit,)
                ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def update_session_analysis(
        self, sid: str, analysis: dict[str, Any] | None, status: str, clear_transcript: bool = False
    ) -> None:
        with self.connect() as conn:
            if clear_transcript:
                conn.execute(
                    "update sessions set analysis=?, analysis_status=?, transcript='[]' where id=?",
                    (json.dumps(analysis) if analysis is not None else None, status, sid),
                )
            else:
                conn.execute(
                    "update sessions set analysis=?, analysis_status=? where id=?",
                    (json.dumps(analysis) if analysis is not None else None, status, sid),
                )

    def update_session_status(self, sid: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute("update sessions set analysis_status=? where id=?", (status, sid))

    def create_challenge(self, challenge: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "insert into challenges(code,key,scenario,lang,difficulty,creator,created,creator_uid,expires_at) "
                "values(?,?,?,?,?,?,?,?,?)",
                (
                    challenge["code"],
                    challenge["key"],
                    challenge["scenario"],
                    challenge["lang"],
                    challenge["difficulty"],
                    challenge["creator"],
                    challenge["created"],
                    challenge.get("creator_uid"),
                    challenge.get("expires_at"),
                ),
            )

    def get_challenge(self, code: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("select * from challenges where code=?", (code,)).fetchone()
        return dict(row) if row else None

    def list_challenges_by_creator(self, uid: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "select * from challenges where creator_uid=? order by created desc", (uid,)
            ).fetchall()
        return [dict(r) for r in rows]

    def list_challenge_sessions(self, code: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "select * from sessions where challenge=? order by created desc", (code,)
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def delete_challenge(self, code: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("delete from challenges where code=?", (code,))
            return cur.rowcount > 0

    def get_settings(self, uid: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("select * from settings where uid=?", (uid,)).fetchone()
        if not row:
            return dict(DEFAULT_SETTINGS)
        return {
            "default_lang": row["default_lang"] or DEFAULT_SETTINGS["default_lang"],
            "default_difficulty": row["default_difficulty"] or DEFAULT_SETTINGS["default_difficulty"],
            "retain_transcripts": bool(row["retain_transcripts"]),
            "retention_days": int(row["retention_days"]) if row["retention_days"] is not None else 30,
        }

    def save_settings(self, uid: str, settings: dict[str, Any]) -> dict[str, Any]:
        merged = {**DEFAULT_SETTINGS, **settings}
        with self.connect() as conn:
            conn.execute(
                "insert into settings(uid,default_lang,default_difficulty,retain_transcripts,retention_days,updated) "
                "values(?,?,?,?,?,?) "
                "on conflict(uid) do update set default_lang=excluded.default_lang, "
                "default_difficulty=excluded.default_difficulty, retain_transcripts=excluded.retain_transcripts, "
                "retention_days=excluded.retention_days, updated=excluded.updated",
                (
                    uid,
                    merged["default_lang"],
                    merged["default_difficulty"],
                    1 if merged["retain_transcripts"] else 0,
                    int(merged["retention_days"]),
                    time.time(),
                ),
            )
            if not merged["retain_transcripts"]:
                conn.execute("update sessions set transcript='[]' where uid=?", (uid,))
            elif int(merged["retention_days"]) > 0:
                cutoff = time.time() - int(merged["retention_days"]) * 86400
                conn.execute("update sessions set transcript='[]' where uid=? and created<?", (uid, cutoff))
        return merged

    def delete_user_data(self, uid: str) -> dict[str, int]:
        with self.connect() as conn:
            s_del = conn.execute("delete from sessions where uid=?", (uid,)).rowcount
            c_del = conn.execute("delete from challenges where creator_uid=?", (uid,)).rowcount
            st_del = conn.execute("delete from settings where uid=?", (uid,)).rowcount
            cs_del = conn.execute("delete from custom_scenarios where uid=?", (uid,)).rowcount
        return {"sessions_deleted": s_del, "challenges_deleted": c_del, "settings_deleted": st_del, "custom_scenarios_deleted": cs_del}

    def delete_sessions(self, uid: str | None = None) -> int:
        with self.connect() as conn:
            if uid:
                return conn.execute("delete from sessions where uid=?", (uid,)).rowcount
            return conn.execute("delete from sessions").rowcount

    def save_custom_scenario(self, scenario: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "insert into custom_scenarios(id,uid,created,category,name,blurb,caller_name,caller_org,persona,context,tactics,paths,red_flags,voice) "
                "values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scenario["id"],
                    scenario.get("uid"),
                    scenario["created"],
                    scenario.get("category", "other"),
                    scenario["name"],
                    scenario["blurb"],
                    scenario["caller_name"],
                    scenario["caller_org"],
                    scenario["persona"],
                    scenario["context"],
                    json.dumps(scenario.get("tactics", [])),
                    scenario["paths"],
                    scenario["red_flags"],
                    scenario.get("voice"),
                ),
            )

    def get_custom_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("select * from custom_scenarios where id=?", (scenario_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["tactics"] = json.loads(d["tactics"]) if d.get("tactics") else []
        return d

    def create_user(self, user: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "insert into users(id,name,email,password_hash,created) values(?,?,?,?,?)",
                (user["id"], user["name"], user["email"].lower(), user["password_hash"], user["created"]),
            )

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("select * from users where email=?", (email.lower(),)).fetchone()
        return dict(row) if row else None

    def get_user_by_id(self, uid: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("select * from users where id=?", (uid,)).fetchone()
        return dict(row) if row else None


class FirestoreRepository(StorageRepository):
    """Cloud Firestore repository for production Cloud Run deployments."""

    def __init__(self, project: str | None = None):
        try:
            from google.cloud import firestore  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "google-cloud-firestore is required when STORAGE_BACKEND=firestore. "
                "Install backend/requirements-cloud.txt."
            ) from exc
        self._firestore = firestore
        self._db = firestore.Client(project=project) if project else firestore.Client()

    def ping(self) -> bool:
        list(self._db.collection("sessions").limit(1).stream())
        return True

    def save_session(self, session: dict[str, Any]) -> None:
        doc = {
            **session,
            "transcript": session.get("transcript", []),
            "share": bool(session.get("share")),
            "analysis_status": session.get("analysis_status", "pending"),
        }
        self._db.collection("sessions").document(session["id"]).set(doc)

    def get_session(self, sid: str) -> dict[str, Any] | None:
        snap = self._db.collection("sessions").document(sid).get()
        return snap.to_dict() if snap.exists else None

    def list_sessions(self, uid: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        query = self._db.collection("sessions")
        if uid:
            query = query.where("uid", "==", uid)
        query = query.order_by("created", direction=self._firestore.Query.DESCENDING).limit(limit)
        return [doc.to_dict() for doc in query.stream()]

    def update_session_analysis(
        self, sid: str, analysis: dict[str, Any] | None, status: str, clear_transcript: bool = False
    ) -> None:
        updates: dict[str, Any] = {"analysis": analysis, "analysis_status": status}
        if clear_transcript:
            updates["transcript"] = []
        self._db.collection("sessions").document(sid).update(updates)

    def update_session_status(self, sid: str, status: str) -> None:
        self._db.collection("sessions").document(sid).update({"analysis_status": status})

    def create_challenge(self, challenge: dict[str, Any]) -> None:
        self._db.collection("challenges").document(challenge["code"]).set(challenge)

    def get_challenge(self, code: str) -> dict[str, Any] | None:
        snap = self._db.collection("challenges").document(code).get()
        return snap.to_dict() if snap.exists else None

    def list_challenges_by_creator(self, uid: str) -> list[dict[str, Any]]:
        query = (
            self._db.collection("challenges")
            .where("creator_uid", "==", uid)
            .order_by("created", direction=self._firestore.Query.DESCENDING)
        )
        return [doc.to_dict() for doc in query.stream()]

    def list_challenge_sessions(self, code: str) -> list[dict[str, Any]]:
        query = (
            self._db.collection("sessions")
            .where("challenge", "==", code)
            .order_by("created", direction=self._firestore.Query.DESCENDING)
        )
        return [doc.to_dict() for doc in query.stream()]

    def delete_challenge(self, code: str) -> bool:
        ref = self._db.collection("challenges").document(code)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def get_settings(self, uid: str) -> dict[str, Any]:
        snap = self._db.collection("users").document(uid).get()
        if not snap.exists:
            return dict(DEFAULT_SETTINGS)
        data = snap.to_dict() or {}
        return {**DEFAULT_SETTINGS, **data.get("settings", {})}

    def save_settings(self, uid: str, settings: dict[str, Any]) -> dict[str, Any]:
        merged = {**DEFAULT_SETTINGS, **settings}
        self._db.collection("users").document(uid).set(
            {"settings": merged, "updated": time.time()}, merge=True
        )
        if not merged["retain_transcripts"]:
            for doc in self._db.collection("sessions").where("uid", "==", uid).stream():
                doc.reference.update({"transcript": []})
        return merged

    def delete_user_data(self, uid: str) -> dict[str, int]:
        s_del = 0
        for doc in self._db.collection("sessions").where("uid", "==", uid).stream():
            doc.reference.delete()
            s_del += 1
        c_del = 0
        for doc in self._db.collection("challenges").where("creator_uid", "==", uid).stream():
            doc.reference.delete()
            c_del += 1
        user_ref = self._db.collection("users").document(uid)
        st_del = 1 if user_ref.get().exists else 0
        if st_del:
            user_ref.delete()
        return {"sessions_deleted": s_del, "challenges_deleted": c_del, "settings_deleted": st_del}

    def delete_sessions(self, uid: str | None = None) -> int:
        deleted = 0
        q = self._db.collection("sessions")
        if uid:
            q = q.where("uid", "==", uid)
        for doc in q.stream():
            doc.reference.delete()
            deleted += 1
        return deleted

    def save_custom_scenario(self, scenario: dict[str, Any]) -> None:
        self._db.collection("custom_scenarios").document(scenario["id"]).set(scenario)

    def get_custom_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        snap = self._db.collection("custom_scenarios").document(scenario_id).get()
        return snap.to_dict() if snap.exists else None

    def create_user(self, user: dict[str, Any]) -> None:
        self._db.collection("users").document(user["id"]).set(
            {**user, "email": user["email"].lower()}
        )

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        docs = list(self._db.collection("users").where("email", "==", email.lower()).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def get_user_by_id(self, uid: str) -> dict[str, Any] | None:
        snap = self._db.collection("users").document(uid).get()
        return snap.to_dict() if snap.exists else None


def create_repository() -> StorageRepository:
    if config.STORAGE_BACKEND == "firestore":
        return FirestoreRepository(project=config.FIRESTORE_PROJECT)
    return SQLiteRepository()


repo: StorageRepository = create_repository()
