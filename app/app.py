"""AIU Campus Lost & Found Portal - Flask application (CSE363 cloud project).

Storage design
  * Item details  -> PostgreSQL (separate container, data on the EBS bind mount)
  * Item photos   -> private S3 bucket, shown through short-lived presigned URLs
                     (credentials come from the EC2 instance profile, never from code)
  * Local dev     -> if S3_BUCKET is empty, photos go to a Docker volume instead,
                     so the stack runs on a laptop without any AWS account.
"""
import logging
import os
import time
import uuid
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

import boto3
import psycopg2
from botocore.config import Config
from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
from werkzeug.utils import secure_filename

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("lostfound")

CATEGORIES = ["ID card", "Keys", "Electronics", "Charger / cable", "Clothing / lab coat",
              "Bag", "Books / notes", "Other"]
BUILDINGS = ["Main building", "Library", "Engineering", "Cafeteria", "Sports hall",
             "Dorms", "Parking / gates", "Other"]
STATUSES = ["lost", "found", "claimed"]
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}

S3_BUCKET = os.getenv("S3_BUCKET", "").strip()
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
PRESIGN_EXPIRY = int(os.getenv("PRESIGN_EXPIRY", "300"))  # seconds
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/app/uploads"))
STAFF_PASSWORD = os.getenv("STAFF_PASSWORD", "")

app = Flask(__name__)
if not os.getenv("SECRET_KEY"):
    log.warning("SECRET_KEY not set - using an insecure development key")
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
    MAX_CONTENT_LENGTH=int(os.getenv("MAX_UPLOAD_MB", "5")) * 1024 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_HTTPONLY=True,
)

# --------------------------------------------------------------------------- database
DB_KW = dict(
    host=os.getenv("POSTGRES_HOST", "db"),
    port=int(os.getenv("POSTGRES_PORT", "5432")),
    dbname=os.getenv("POSTGRES_DB", "lostfound"),
    user=os.getenv("POSTGRES_USER", "lostfound"),
    password=os.getenv("POSTGRES_PASSWORD", ""),
    connect_timeout=5,
)
_pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          SERIAL PRIMARY KEY,
    title       VARCHAR(120) NOT NULL,
    category    VARCHAR(40)  NOT NULL,
    building    VARCHAR(60)  NOT NULL,
    status      VARCHAR(10)  NOT NULL CHECK (status IN ('lost','found','claimed')),
    description TEXT         NOT NULL DEFAULT '',
    contact     VARCHAR(120) NOT NULL,
    photo_key   TEXT,
    claimed_by  VARCHAR(120),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_items_status ON items (status);
"""


def get_pool():
    """One pool per worker process, created lazily (after gunicorn forks)."""
    global _pool
    if _pool is None:
        _pool = ThreadedConnectionPool(1, 5, **DB_KW)
    return _pool


@contextmanager
def db_cursor():
    pool = get_pool()
    conn = pool.getconn()
    try:  # drop connections left stale by a database restart instead of failing the request
        with conn.cursor() as ping:
            ping.execute("SELECT 1")
        conn.rollback()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        pool.putconn(conn, close=True)
        conn = pool.getconn()
    broken = False
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        broken = True  # e.g. the db container was restarted: drop this connection
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn, close=broken)


def init_db(retries=15, delay=2):
    for attempt in range(1, retries + 1):
        try:
            with db_cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(727001)")  # workers start together
                cur.execute(SCHEMA)
            log.info("database ready")
            return
        except psycopg2.OperationalError as exc:
            log.warning("database not ready (%s/%s): %s", attempt, retries, str(exc).strip())
            time.sleep(delay)
    raise RuntimeError("database not reachable")


# --------------------------------------------------------------------------- photos
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        # No keys here: boto3 finds the EC2 instance-profile credentials by itself.
        _s3 = boto3.client("s3", region_name=AWS_REGION, config=Config(signature_version="s3v4"))
    return _s3


def store_photo(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    ext = Path(secure_filename(file_storage.filename)).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("Photo must be a .jpg, .png or .webp file.")
    key = f"photos/{uuid.uuid4().hex}{ext}"
    if S3_BUCKET:
        s3().upload_fileobj(file_storage.stream, S3_BUCKET, key,
                            ExtraArgs={"ContentType": file_storage.mimetype or "image/jpeg"})
    else:
        path = UPLOAD_DIR / key
        path.parent.mkdir(parents=True, exist_ok=True)
        file_storage.save(path)
    return key


def photo_url(key):
    if not key:
        return None
    if S3_BUCKET:
        return s3().generate_presigned_url(
            "get_object", Params={"Bucket": S3_BUCKET, "Key": key}, ExpiresIn=PRESIGN_EXPIRY)
    return url_for("local_photo", key=key)


# --------------------------------------------------------------------------- helpers
def staff_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("staff"):
            flash("Staff sign-in required.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


@app.context_processor
def inject_globals():
    return dict(CATEGORIES=CATEGORIES, BUILDINGS=BUILDINGS, STATUSES=STATUSES,
                is_staff=bool(session.get("staff")))


def search_items(q="", category="", building="", status=""):
    sql, params = "SELECT * FROM items WHERE TRUE", []
    if q:
        sql += " AND (title ILIKE %s OR description ILIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    for column, value in (("category", category), ("building", building), ("status", status)):
        if value:
            sql += f" AND {column} = %s"
            params.append(value)
    sql += " ORDER BY created_at DESC LIMIT 100"
    with db_cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def get_item(item_id):
    with db_cursor() as cur:
        cur.execute("SELECT * FROM items WHERE id = %s", (item_id,))
        return cur.fetchone()


# --------------------------------------------------------------------------- routes
@app.get("/")
def index():
    filters = {k: request.args.get(k, "").strip() for k in ("q", "category", "building", "status")}
    items = search_items(**filters)
    for item in items:
        item["photo_url"] = photo_url(item["photo_key"])
    return render_template("index.html", items=items, filters=filters)


@app.route("/report", methods=["GET", "POST"])
def report():
    if request.method == "POST":
        f = request.form
        title, contact = f.get("title", "").strip(), f.get("contact", "").strip()
        category, building, status = f.get("category", ""), f.get("building", ""), f.get("status", "")
        error = None
        if not title or not contact:
            error = "Title and contact details are required."
        elif category not in CATEGORIES or building not in BUILDINGS or status not in ("lost", "found"):
            error = "Choose a valid category, building and status."
        if not error:
            try:
                key = store_photo(request.files.get("photo"))
            except ValueError as exc:
                error, key = str(exc), None
            except Exception:
                log.exception("photo upload failed")
                error, key = "The photo could not be saved. Try again without a photo.", None
        if error:
            flash(error, "error")
            return render_template("report.html", form=f), 400
        with db_cursor() as cur:
            cur.execute(
                """INSERT INTO items (title, category, building, status, description, contact, photo_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (title[:120], category, building, status, f.get("description", "").strip(),
                 contact[:120], key))
            item_id = cur.fetchone()["id"]
        log.info("item %s created (%s)", item_id, status)
        flash("Report saved.", "ok")
        return redirect(url_for("item_detail", item_id=item_id))
    return render_template("report.html", form={})


@app.get("/item/<int:item_id>")
def item_detail(item_id):
    item = get_item(item_id)
    if not item:
        abort(404)
    item["photo_url"] = photo_url(item["photo_key"])
    return render_template("item.html", item=item)


@app.post("/item/<int:item_id>/status")
@staff_required
def update_status(item_id):
    status = request.form.get("status", "")
    if status not in STATUSES:
        abort(400)
    claimed_by = request.form.get("claimed_by", "").strip()[:120] or None
    with db_cursor() as cur:
        cur.execute("""UPDATE items SET status=%s, claimed_by=%s, updated_at=now()
                       WHERE id=%s RETURNING id""", (status, claimed_by, item_id))
        if not cur.fetchone():
            abort(404)
    log.info("item %s status -> %s", item_id, status)
    flash(f"Status changed to {status}.", "ok")
    return redirect(url_for("item_detail", item_id=item_id))


@app.route("/staff/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if STAFF_PASSWORD and request.form.get("password") == STAFF_PASSWORD:
            session["staff"] = True
            return redirect(request.args.get("next") or url_for("index"))
        flash("Wrong password.", "error")
    return render_template("login.html")


@app.post("/staff/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.get("/api/items")
def api_items():
    args = {k: request.args.get(k, "").strip() for k in ("q", "category", "building", "status")}
    rows = search_items(**args)
    return jsonify([{**r, "created_at": r["created_at"].isoformat(),
                     "updated_at": r["updated_at"].isoformat(),
                     "photo_url": photo_url(r["photo_key"])} for r in rows])


@app.get("/health")
def health():
    """Used by the Docker HEALTHCHECK and by the T2/T8 tests."""
    try:
        with db_cursor() as cur:
            cur.execute("SELECT 1")
        return jsonify(status="ok", db="up", photos="s3" if S3_BUCKET else "local-volume")
    except Exception as exc:  # noqa: BLE001
        log.error("health check failed: %s", exc)
        return jsonify(status="degraded", db="down"), 503


@app.get("/local-photo/<path:key>")
def local_photo(key):
    if S3_BUCKET:
        abort(404)
    return send_from_directory(UPLOAD_DIR, key)


init_db()
