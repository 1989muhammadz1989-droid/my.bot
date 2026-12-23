import os
import glob
import json
import sqlite3
import random
import threading
import logging
import sys
from flask import Flask, render_template, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static", template_folder="templates")

DB_FILE = "database.db"
GAMES_DIR = "games"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ----------------------------------------------------
# 1. تهيئة قاعدة البيانات الموحدة مع البوت
# ----------------------------------------------------
def get_db():
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()
    
    # جدول مستخدمي تلجرام الموحد
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            phone TEXT,
            balance REAL DEFAULT 0.0,
            free_spins INTEGER DEFAULT 0,
            games_played INTEGER DEFAULT 0,
            total_spent REAL DEFAULT 0.0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # جدول التحكم اللحظي بخوارزميات الألعاب
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS game_settings (
            game_id TEXT PRIMARY KEY,
            loss_rate REAL DEFAULT 60.0,
            normal_rate REAL DEFAULT 25.0,
            medium_rate REAL DEFAULT 10.0,
            high_rate REAL DEFAULT 4.5,
            mega_rate REAL DEFAULT 0.5
        )
    """)
    
    # جدول إعدادات البوت والعجلة
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    
    # جدول سجلات العمليات والألعاب
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            action TEXT,
            amount REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    conn.commit()
    conn.close()

init_db()

# ----------------------------------------------------
# 2. قراءة مجلد الألعاب ديناميكياً (Files & Subdirectories)
# ----------------------------------------------------
def load_games():
    """قراءة وفحص مجلد games ديناميكياً لإضافة أي لعبة حية جديدة فوراً"""
    games = {}
    if not os.path.exists(GAMES_DIR):
        os.makedirs(GAMES_DIR)

    conn = get_db()
    cursor = conn.cursor()

    # البحث عن ملفات .json المباشرة أو داخل مجلدات فرعية في games/
    json_files = glob.glob(os.path.join(GAMES_DIR, "*.json")) + glob.glob(os.path.join(GAMES_DIR, "*", "*.json"))

    for filepath in json_files:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                gdata = json.load(f)
                g_id = gdata.get("id")
                if not g_id:
                    continue

                # جلب الخوارزمية من قاعدة البيانات أو استخدام الافتراضية
                cursor.execute("SELECT * FROM game_settings WHERE game_id = ?", (g_id,))
                row = cursor.fetchone()

                if row:
                    algo = {
                        "loss_rate": row["loss_rate"],
                        "normal_rate": row["normal_rate"],
                        "medium_rate": row["medium_rate"],
                        "high_rate": row["high_rate"],
                        "mega_rate": row["mega_rate"]
                    }
                else:
                    default_algo = gdata.get("default_algo", {
                        "loss_rate": 60.0,
                        "normal_rate": 25.0,
                        "medium_rate": 10.0,
                        "high_rate": 4.5,
                        "mega_rate": 0.5
                    })
                    cursor.execute("""
                        INSERT OR IGNORE INTO game_settings (game_id, loss_rate, normal_rate, medium_rate, high_rate, mega_rate)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (g_id, default_algo["loss_rate"], default_algo["normal_rate"],
                          default_algo["medium_rate"], default_algo["high_rate"], default_algo["mega_rate"]))
                    conn.commit()
                    algo = default_algo

                gdata["algo"] = algo
                games[g_id] = gdata
        except Exception as e:
            logger.error(f"خطأ في تحميل اللعبة {filepath}: {e}")

    conn.close()
    return games

# ----------------------------------------------------
# 3. الصفحات الرئيسية والتشغيل الديناميكي للالعاب الحية
# ----------------------------------------------------
@app.route("/", methods=["GET", "HEAD"])
def index():
    index_file = os.path.join(app.template_folder, "index.html")
    if os.path.exists(index_file):
        try:
            return render_template("index.html")
        except Exception as e:
            logger.error(f"خطأ في عرض index.html: {e}")
            return "Bot & Web Server are running!", 200
    return "Bot & Web Server are running!", 200

@app.route("/health", methods=["GET", "HEAD"])
@app.route("/ping", methods=["GET", "HEAD"])
def health_check():
    return jsonify({"status": "ok", "message": "Bot & Web Server are running!"}), 200

@app.route("/games", methods=["GET", "HEAD"])
def games_page():
    games_file = os.path.join(app.template_folder, "games.html")
    if os.path.exists(games_file):
        try:
            return render_template("games.html")
        except Exception as e:
            logger.error(f"خطأ في عرض games.html: {e}")
            return "Games Page", 200
    return "Games Page", 200

@app.route("/wheel", methods=["GET", "HEAD"])
def wheel_page():
    wheel_file = os.path.join(app.template_folder, "wheel.html")
    if os.path.exists(wheel_file):
        try:
            return render_template("wheel.html")
        except Exception as e:
            logger.error(f"خطأ في عرض wheel.html: {e}")
            return "Wheel Page", 200
    return "Wheel Page", 200

# مسار تشغيل الألعاب الحية التفاعلية تلقائياً عبر ID اللعبة
@app.route("/play/<game_id>")
def play_live_game(game_id):
    # 1. البحث عن ملف index.html داخل مجلد اللعبة (مثل games/rocket/index.html)
    subfolder_html = os.path.join(GAMES_DIR, game_id, "index.html")
    if os.path.exists(subfolder_html):
        return send_from_directory(os.path.join(GAMES_DIR, game_id), "index.html")
        
    # 2. البحث عن ملف HTML منفصل (مثل games/rocket.html)
    standalone_html = os.path.join(GAMES_DIR, f"{game_id}.html")
    if os.path.exists(standalone_html):
        return send_from_directory(GAMES_DIR, f"{game_id}.html")
        
    # 3. العودة للصفحة الرئيسية بحال عدم وجود ملف خاص باللعبة
    index_file = os.path.join(app.template_folder, "index.html")
    if os.path.exists(index_file):
        try:
            return render_template("index.html", game_id=game_id)
        except Exception as e:
            logger.error(f"خطأ في عرض index.html: {e}")
            return f"Game {game_id}", 200
    return f"Game {game_id}", 200

# خدمة الملفات الثابتة للألعاب (الخلفيات الحية، الأصوات، الصور، والـ JS)
@app.route("/games/<path:filename>")
def serve_game_files(filename):
    return send_from_directory(GAMES_DIR, filename)

# ----------------------------------------------------
# 4. APIs بيانات المستخدمين والألعاب
# ----------------------------------------------------
@app.route("/api/user/get", methods=["GET"])
def get_user():
    user_id = request.args.get("user_id") or request.args.get("telegram_id")
    if not user_id:
        return jsonify({"success": False, "message": "user_id مطلوب"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, full_name, balance, free_spins FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()

    if not user:
        cursor.execute("INSERT INTO users (user_id, full_name, balance, free_spins) VALUES (?, ?, 0.0, 0)",
                       (user_id, f"User_{user_id}"))
        conn.commit()
        balance = 0.0
        free_spins = 0
        full_name = f"User_{user_id}"
    else:
        balance = user["balance"] or 0.0
        free_spins = user["free_spins"] or 0
        full_name = user["full_name"] or f"User_{user_id}"

    conn.close()
    return jsonify({
        "success": True,
        "user_id": int(user_id),
        "full_name": full_name,
        "balance": balance,
        "free_spins": free_spins
    })

@app.route("/api/games", methods=["GET"])
def api_games():
    games = load_games()
    return jsonify({"success": True, "games": list(games.values())})

# ----------------------------------------------------
# 5. محرك تشغيل اللعبة والخصم/الإضافة اللحظي
# ----------------------------------------------------
@app.route("/api/play", methods=["POST"])
def play_game():
    data = request.json or {}
    user_id = str(data.get("user_id") or data.get("telegram_id", ""))
    game_id = data.get("game_id", "")

    try:
        bet_amount = round(float(data.get("bet_amount", 0)), 2)
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "مبلغ الرهان غير صالح"}), 400

    if not user_id or not game_id or bet_amount <= 0:
        return jsonify({"success": False, "message": "بيانات غير صالحة"}), 400

    games = load_games()
    if game_id not in games:
        return jsonify({"success": False, "message": "اللعبة غير موجودة"}), 404

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()

    if not user:
        conn.close()
        return jsonify({"success": False, "message": "المستخدم غير موجود"}), 404

    current_balance = user["balance"] if user["balance"] is not None else 0.0

    # منع التشغيل نهائياً إن لم يكن هناك رصيد كافٍ
    if current_balance < bet_amount:
        conn.close()
        return jsonify({"success": False, "message": "رصيدك غير كافٍ للعب"}), 400

    game = games[game_id]
    algo = game["algo"]

    # سحب الخوارزمية المحددة واستخراج النتيجة بموجب الاحتمالات الحالية
    tiers = ["loss", "normal", "medium", "high", "mega"]
    weights = [
        algo["loss_rate"],
        algo["normal_rate"],
        algo["medium_rate"],
        algo["high_rate"],
        algo["mega_rate"]
    ]
    chosen_tier = random.choices(tiers, weights=weights, k=1)[0]

    if chosen_tier == "loss":
        multiplier = 0.0
        tier_label = "خسارة"
    elif chosen_tier == "normal":
        multiplier = round(random.uniform(1.2, 5.0), 2)
        tier_label = "ربح عادي (حتى 5x)"
    elif chosen_tier == "medium":
        multiplier = round(random.uniform(5.1, 10.0), 2)
        tier_label = "ربح متوسط (حتى 10x)"
    elif chosen_tier == "high":
        multiplier = round(random.uniform(10.1, 50.0), 2)
        tier_label = "ربح عالي (حتى 50x)"
    elif chosen_tier == "mega":
        multiplier = round(random.uniform(50.1, 500.0), 2)
        tier_label = "ربح ضخم (حتى 500x)"

    win_amount = round(bet_amount * multiplier, 2)
    net_change = round(win_amount - bet_amount, 2)

    # تحديث الرصيد ذرياً بحسب الربح/الخسارة فقط، مع التأكد من وجود الرصيد
    cursor.execute("""
        UPDATE users 
        SET balance = round(balance + ?, 2), 
            total_spent = total_spent + ?, 
            games_played = games_played + 1, 
            updated_at = CURRENT_TIMESTAMP 
        WHERE user_id = ? AND balance >= ?
    """, (net_change, bet_amount, user_id, bet_amount))

    if cursor.rowcount == 0:
        conn.close()
        return jsonify({"success": False, "message": "رصيدك غير كافٍ للعب"}), 400

    cursor.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    new_balance = cursor.fetchone()["balance"]

    # تسجيل العملية في السجلات
    cursor.execute("INSERT INTO logs (user_id, action, amount) VALUES (?, ?, ?)",
                   (user_id, f"لعب {game_id} (مضاعف: {multiplier}x)", net_change))

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "game_id": game_id,
        "tier": chosen_tier,
        "tier_label": tier_label,
        "multiplier": multiplier,
        "bet_amount": bet_amount,
        "win_amount": win_amount,
        "net_change": net_change,
        "new_balance": new_balance
    })

# ----------------------------------------------------
# 6. محرك عجلة الحظ (يستجيب لخوارزميات البوت + إشعار العميل وقناة المدير)
# ----------------------------------------------------
@app.route("/api/wheel/spin", methods=["POST"])
def spin_wheel():
    data = request.json or {}
    user_id = str(data.get("user_id", ""))

    if not user_id:
        return jsonify({"success": False, "message": "user_id مطلوب"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT full_name, balance, free_spins FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()

    if not user or (user["free_spins"] or 0) <= 0:
        conn.close()
        return jsonify({"success": False, "message": "ليس لديك لفات مجانية متاحة!"}), 400

    full_name = user["full_name"] or f"User_{user_id}"

    keys = [
        'wheel_prob_luck', 'wheel_prob_5', 'wheel_prob_10', 'wheel_prob_15',
        'wheel_prob_try_again', 'wheel_prob_25', 'wheel_prob_50', 'wheel_prob_100',
        'wheel_prob_250', 'wheel_prob_dep_bonus_20', 'wheel_prob_500', 'wheel_prob_1000'
    ]
    defaults = {
        'wheel_prob_luck': 25.0, 'wheel_prob_5': 20.0, 'wheel_prob_10': 15.0, 'wheel_prob_15': 10.0,
        'wheel_prob_try_again': 15.0, 'wheel_prob_25': 7.0, 'wheel_prob_50': 4.0, 'wheel_prob_100': 2.0,
        'wheel_prob_250': 1.0, 'wheel_prob_dep_bonus_20': 0.8, 'wheel_prob_500': 0.15, 'wheel_prob_1000': 0.05
    }

    probs = {}
    for k in keys:
        cursor.execute("SELECT value FROM settings WHERE key = ?", (k,))
        row = cursor.fetchone()
        probs[k] = float(row["value"]) if row else defaults[k]

    outcomes = ["luck", "5", "10", "15", "try_again", "25", "50", "100", "250", "dep_bonus_20", "500", "1000"]
    weights = [probs[f"wheel_prob_{o}"] for o in outcomes]

    result = random.choices(outcomes, weights=weights, k=1)[0]

    reward_balance = 0.0
    spins_change = -1

    if result.isdigit():
        reward_balance = float(result)
    elif result == "try_again":
        spins_change = 0

    cursor.execute("""
        UPDATE users 
        SET balance = round(balance + ?, 2), 
            free_spins = max(0, free_spins + ?) 
        WHERE user_id = ? AND free_spins > 0
    """, (reward_balance, spins_change, user_id))

    cursor.execute("SELECT balance, free_spins FROM users WHERE user_id = ?", (user_id,))
    updated_user = cursor.fetchone()
    new_balance = float(updated_user["balance"] or 0.0)
    new_spins = int(updated_user["free_spins"] or 0)

    cursor.execute("INSERT INTO logs (user_id, action, amount) VALUES (?, ?, ?)",
                   (user_id, f"دوران عجلة الحظ (النتيجة: {result})", reward_balance))

    # جلب قناة إشعارات العجلة المخصصة للمدير
    cursor.execute("SELECT value FROM settings WHERE key = 'wheel_channel_id'")
    ch_row = cursor.fetchone()
    wheel_ch_raw = (ch_row["value"] if ch_row and ch_row["value"] else "").strip()

    conn.commit()
    conn.close()

    # تجهيز نص النتيجة وإرسال إشعار للعميل وقناة المدير في الخلفية
    def _send_wheel_notifications():
        result_labels = {
            "luck": "حظ أوفر",
            "try_again": "حاول مرة أخرى (إعادة لفة)",
            "dep_bonus_20": "بونص شحن 20%"
        }
        result_text = f"{reward_balance:,.2f} NPS" if result.isdigit() else result_labels.get(result, str(result))

        # 1) إشعار العميل داخل البوت (يصل فقط للأرباح النقدية)
        if reward_balance > 0:
            user_msg = (
                f"🎉 مبروك! ربحت في عجلة الحظ! 🎡\n"
                f"✨ ─────────────────── ✨\n"
                f"🎁 مبلغ الربح: {reward_balance:,.2f} NPS\n"
                f"💰 رصيدك الحالي: {new_balance:,.2f} NPS\n"
                f"🔄 لفاتك المتبقية: {new_spins} لفة\n"
                f"✨ ─────────────────── ✨"
            )
            _send_tg_message_sync(user_id, user_msg)

        # 2) إشعار قناة ربح العجلة المخصصة للمدير
        if wheel_ch_raw:
            ch_target = _normalize_tg_target(wheel_ch_raw)
            if ch_target:
                ch_msg = (
                    f"🎡 إشعار نتيجة عجلة الحظ:\n"
                    f"✨ ─────────────────── ✨\n"
                    f"👤 اسم المستخدم: {full_name}\n"
                    f"🆔 ايدي الحساب: {user_id}\n"
                    f"💰 الرصيد الحالي: {new_balance:,.2f} NPS\n"
                    f"🔄 عدد لفاته المتبقية: {new_spins} لفة\n"
                    f"🎁 نتيجة اللفة: {result_text}\n"
                    f"✨ ─────────────────── ✨"
                )
                _send_tg_message_sync(ch_target, ch_msg)

    threading.Thread(target=_send_wheel_notifications, daemon=True).start()

    return jsonify({
        "success": True,
        "result": result,
        "reward_balance": reward_balance,
        "new_balance": new_balance,
        "new_free_spins": new_spins
    })

# ----------------------------------------------------
# 7. التحكم التلقائي بالخوارزميات (Admin APIs)
# ----------------------------------------------------
@app.route("/api/admin/algo/update", methods=["POST"])
def admin_update_algo():
    data = request.json or {}
    game_id = data.get("game_id")
    loss_rate = float(data.get("loss_rate", 60.0))
    normal_rate = float(data.get("normal_rate", 25.0))
    medium_rate = float(data.get("medium_rate", 10.0))
    high_rate = float(data.get("high_rate", 4.5))
    mega_rate = float(data.get("mega_rate", 0.5))

    total = loss_rate + normal_rate + medium_rate + high_rate + mega_rate
    if round(total, 1) != 100.0:
        return jsonify({"success": False, "message": f"مجموع النسب يجب أن يساوي 100% (المجموع الحالي: {total}%)"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO game_settings (game_id, loss_rate, normal_rate, medium_rate, high_rate, mega_rate)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(game_id) DO UPDATE SET
            loss_rate=excluded.loss_rate,
            normal_rate=excluded.normal_rate,
            medium_rate=excluded.medium_rate,
            high_rate=excluded.high_rate,
            mega_rate=excluded.mega_rate
    """, (game_id, loss_rate, normal_rate, medium_rate, high_rate, mega_rate))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "message": f"تم تحديث خوارزمية {game_id} وتطبيقها فوراً!"})

@app.route("/api/admin/users", methods=["GET"])
def admin_users():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, full_name, phone, balance, free_spins, total_spent FROM users ORDER BY updated_at DESC")
    users = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({"success": True, "users": users})

@app.route("/api/admin/user/update-balance", methods=["POST"])
def admin_update_balance():
    data = request.json or {}
    user_id = data.get("user_id")
    new_balance = data.get("balance")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET balance = ? WHERE user_id = ?", (float(new_balance), str(user_id)))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "تم تعديل الرصيد بنجاح!"})


# ----------------------------------------------------
# 7.1 API التحقق من الهاتف وإرسال إشعار القناة (بدون تغيير الأنظمة السابقة)
# ----------------------------------------------------
import urllib.request as _urllib_request

_BOT_TOKEN_FALLBACK = os.getenv("BOT_TOKEN", "9255994713:AAE7MNzque0Jf59MMe00RmQmBVuzUEsCkBU")
_DEFAULT_ADMIN_FALLBACK = int(os.getenv("ADMIN_ID", "7255100997"))

def _normalize_tg_target(raw: str):
    if not raw:
        return None
    s = str(raw).strip()
    if s.lstrip("-").isdigit():
        return int(s)
    if s.startswith("https://t.me/"):
        s = "@" + s.split("https://t.me/", 1)[1].split("/", 1)[0].strip()
    if not s.startswith("@"):
        s = "@" + s
    return s

def _send_tg_message_sync(chat_id, text: str, reply_markup: dict = None):
    if not _BOT_TOKEN_FALLBACK or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{_BOT_TOKEN_FALLBACK}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        req = _urllib_request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with _urllib_request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception as e:
        logger.warning(f"Telegram sendMessage failed for {chat_id}: {e}")
        return False

def _get_device_channel_target():
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT value FROM settings WHERE key = 'device_channel_id'")
        row = cur.fetchone()
        conn.close()
        raw = (row["value"] if row and row["value"] else "@mobailegoldn").strip()
    except Exception:
        raw = "@mobailegoldn"
    targets = []
    t1 = _normalize_tg_target(raw)
    if t1 is not None:
        targets.append(t1)
    t2 = _normalize_tg_target("@mobailegoldn")
    if t2 is not None and t2 not in targets:
        targets.append(t2)
    return targets

@app.route("/api/device/verify", methods=["POST"])
def api_device_verify():
    data = request.json or {}
    user_id = data.get("user_id")
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "user_id غير صالح"}), 400

    device_id = str(data.get("device_id", "")).strip()
    ip = str(data.get("ip") or request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")).split(",")[0].strip()
    country = str(data.get("country", "")).strip().upper()
    city = str(data.get("city", "")).strip()
    is_vpn = bool(data.get("is_vpn", False))
    full_name = str(data.get("full_name", "لاعب")).strip() or "لاعب"
    username = str(data.get("username", "")).strip()
    uname_str = f"@{username}" if username else "بدون معرف"
    location = f"{country} - {city}".strip(" -") or "غير معروف"

    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT user_id, full_name, device_override_approved, device_verified, device_id FROM users WHERE user_id = ?", (user_id,))
    existing = cur.fetchone()
    if existing:
        full_name = existing["full_name"] or full_name
        override_ok = int(existing["device_override_approved"] or 0)
    else:
        override_ok = 0
        cur.execute("INSERT OR IGNORE INTO users (user_id, full_name, balance, free_spins, step) VALUES (?, ?, 0.0, 0, 'device_verify')", (user_id, full_name))

    targets = _get_device_channel_target()

    cur.execute("SELECT COUNT(DISTINCT user_id) FROM users WHERE device_id = ? AND device_verified = 1 AND user_id != ?", (device_id, user_id))
    other_accounts = int(cur.fetchone()[0] or 0) if device_id else 0
    accounts_count = other_accounts + 1

    if is_vpn:
        cur.execute("""
            UPDATE users
            SET device_verified = 0, device_id = ?, device_ip = ?, device_country = ?, device_city = ?, step = 'device_verify', updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
        """, (device_id, ip, country, city, user_id))
        conn.commit()
        conn.close()
        msg = (
            f"⚠️ تنبيه: شخص فات ومشغل VPN!\n"
            f"👤 الاسم: {full_name}\n"
            f"🔖 المعرف: {uname_str}\n"
            f"🆔 ايدي الحساب: {user_id}\n"
            f"📱 ايدي الجوال: {device_id}\n"
            f"🔢 عدد حساباته: {accounts_count}\n"
            f"🌐 IP: {ip}\n"
            f"📍 الموقع: {location}"
        )
        for t in targets:
            if _send_tg_message_sync(t, msg):
                break
        return jsonify({"success": False, "reason": "vpn", "message": "طفي التطبيق وارجع عيد"}), 200

    if country and country not in ("SY", "SYRIA"):
        cur.execute("""
            UPDATE users
            SET device_verified = 0, device_id = ?, device_ip = ?, device_country = ?, device_city = ?, step = 'device_verify', updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
        """, (device_id, ip, country, city, user_id))
        conn.commit()
        conn.close()
        msg = (
            f"🌍 تنبيه: محاولة دخول من خارج سوريا!\n"
            f"👤 الاسم: {full_name}\n"
            f"🔖 المعرف: {uname_str}\n"
            f"🆔 ايدي الحساب: {user_id}\n"
            f"📱 ايدي الجوال: {device_id}\n"
            f"🔢 عدد حساباته: {accounts_count}\n"
            f"🌐 IP: {ip}\n"
            f"📍 الموقع: {location}"
        )
        for t in targets:
            if _send_tg_message_sync(t, msg):
                break
        return jsonify({"success": False, "reason": "outside_syria", "message": "هذا البوت مخصص للسوريين فقط"}), 200

    if device_id and other_accounts > 0 and override_ok != 1:
        cur.execute("""
            UPDATE users
            SET device_verified = 0, device_id = ?, device_ip = ?, device_country = ?, device_city = ?, step = 'device_verify', updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
        """, (device_id, ip, country, city, user_id))
        conn.commit()
        conn.close()
        msg = (
            f"🚨 تنبيه: محاولة دخول من نفس الجوال (حساب مكرر)!\n"
            f"👤 الاسم: {full_name}\n"
            f"🔖 المعرف: {uname_str}\n"
            f"🆔 ايدي الحساب: {user_id}\n"
            f"📱 ايدي الجوال: {device_id}\n"
            f"🔢 عدد حساباته: {accounts_count}\n"
            f"🌐 IP: {ip}\n"
            f"📍 الموقع: {location}"
        )
        kb = {"inline_keyboard": [[{"text": "تمشيها؟", "callback_data": f"allow_dev_{user_id}"}]]}
        for t in targets:
            if _send_tg_message_sync(t, msg, reply_markup=kb):
                break
        return jsonify({"success": False, "reason": "duplicate", "message": "مابصير تاخد حسابين من نفس الجوال لكل جوال حساب"}), 200

    cur.execute("""
        UPDATE users
        SET device_verified = 1, is_verified = 1, device_id = ?, device_ip = ?, device_country = ?, device_city = ?, step = 'channels', updated_at = CURRENT_TIMESTAMP
        WHERE user_id = ?
    """, (device_id, ip, country, city, user_id))
    conn.commit()
    conn.close()

    msg = (
        f"📱 معلومات جوال عميل جديد:\n"
        f"👤 الاسم: {full_name}\n"
        f"🔖 المعرف: {uname_str}\n"
        f"🆔 ايدي الحساب: {user_id}\n"
        f"📱 ايدي الجوال: {device_id}\n"
        f"🔢 عدد حساباته: {accounts_count}\n"
        f"🌐 IP: {ip}\n"
        f"📍 الموقع: {location}"
    )
    sent_channel = False
    for t in targets:
        if _send_tg_message_sync(t, msg):
            sent_channel = True
            break

    _send_tg_message_sync(
        user_id,
        "✅ تم التحقق من الهاتف بنجاح! تم الانتقال للخطوة الثانية، أرسل /start أو اضغط تحقق من الاشتراك."
    )

    return jsonify({"success": True, "verified": True, "next_step": "channels", "channel_notified": sent_channel})

# ----------------------------------------------------
# 8. تشغيل البوت بالتوازي مع السيرفر
# ----------------------------------------------------
def start_bot_thread():
    """تشغيل بوت التليجرام في الخلفية لمنع تعارضه مع سيرفر Flask"""
    for candidate in ("bot-2.py", "bot.py", "bot (4) (18).py"):
        if os.path.exists(candidate):
            logger.info(f"بدء تشغيل ملف البوت ({candidate}) في مسار خلفي...")
            python_cmd = sys.executable or "python"
            os.system(f'"{python_cmd}" "{candidate}"')
            return

if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
    threading.Thread(target=start_bot_thread, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
