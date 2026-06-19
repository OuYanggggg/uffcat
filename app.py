"""
油芙芙 (Uff) 猫咪展示网站 v2
功能: 照片展示、猫咪档案、留言板、表情反应、幻灯片、相册分类、访客统计、暗色模式
"""
import os
import sqlite3
import uuid
import hashlib
import secrets
import json
from datetime import datetime
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, jsonify, session, send_from_directory, g
)
from werkzeug.utils import secure_filename

# ─── Config ───────────────────────────────────────────
app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')
DB_PATH = os.path.join(BASE_DIR, 'data', 'uff.db')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'}
ADMIN_PASSWORD = 'uff2024'

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)


# ─── Database ─────────────────────────────────────────
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS albums (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            cover_photo_id INTEGER,
            sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            original_name TEXT,
            title TEXT DEFAULT '',
            description TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            album_id INTEGER DEFAULT 0,
            is_favorite INTEGER DEFAULT 0,
            sort_order INTEGER DEFAULT 0,
            taken_at TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (album_id) REFERENCES albums(id) ON DELETE SET DEFAULT
        );

        CREATE TABLE IF NOT EXISTS reactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_id INTEGER NOT NULL,
            reaction_type TEXT NOT NULL,
            visitor_id TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (photo_id) REFERENCES photos(id) ON DELETE CASCADE,
            UNIQUE(photo_id, reaction_type, visitor_id)
        );

        CREATE TABLE IF NOT EXISTS guestbook (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nickname TEXT NOT NULL,
            message TEXT NOT NULL,
            avatar_color TEXT DEFAULT '#f472b6',
            is_approved INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS cat_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            name TEXT DEFAULT '油芙芙',
            nickname TEXT DEFAULT 'Uff',
            breed TEXT DEFAULT '',
            birthday TEXT DEFAULT '',
            gender TEXT DEFAULT '',
            color TEXT DEFAULT '',
            personality TEXT DEFAULT '',
            likes TEXT DEFAULT '',
            dislikes TEXT DEFAULT '',
            bio TEXT DEFAULT '',
            fun_facts TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS mood_status (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emoji TEXT NOT NULL,
            text TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS visits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_id TEXT,
            page TEXT DEFAULT '/',
            ip_address TEXT,
            user_agent TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS site_config (
            key TEXT PRIMARY KEY,
            value TEXT
        );
    ''')

    # Default config
    defaults = {
        'site_title': '油芙芙的小窝',
        'site_subtitle': 'Uff · 世界上最可爱的小猫咪',
        'welcome_message': '欢迎来到油芙芙的专属小窝 🐱',
        'cat_name': '油芙芙',
        'cat_nickname': 'Uff',
        'admin_password_hash': hashlib.sha256(ADMIN_PASSWORD.encode()).hexdigest(),
        'bg_music_url': '',
        'theme_color': '#f472b6',
        'guestbook_enabled': '1',
    }
    for k, v in defaults.items():
        conn.execute(
            'INSERT OR IGNORE INTO site_config (key, value) VALUES (?, ?)',
            (k, v)
        )

    # Default cat profile
    conn.execute('''
        INSERT OR IGNORE INTO cat_profile (id, name, nickname, breed, birthday, gender, color, personality, likes, dislikes, bio, fun_facts)
        VALUES (1, '油芙芙', 'Uff', '', '', '', '', '温柔、粘人、爱撒娇', '被摸头、小鱼干、晒太阳', '洗澡、剪指甲', '我是世界上最可爱的小猫咪~', '')
    ''')

    # Default moods
    default_moods = [
        ('😴', '正在睡觉觉'),
        ('🐾', '在屋里跑酷'),
        ('🍤', '等小鱼干投喂'),
        ('😸', '心情超好！'),
        ('🙀', '被吓到了...'),
        ('🥰', '在撒娇中~'),
    ]
    for emoji, text in default_moods:
        conn.execute(
            'INSERT OR IGNORE INTO mood_status (emoji, text) SELECT ?, ? WHERE NOT EXISTS (SELECT 1 FROM mood_status WHERE emoji=? AND text=?)',
            (emoji, text, emoji, text)
        )

    conn.commit()
    conn.close()


def get_config(key, default=''):
    db = get_db()
    row = db.execute('SELECT value FROM site_config WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


def set_config(key, value):
    db = get_db()
    db.execute('INSERT OR REPLACE INTO site_config (key, value) VALUES (?, ?)', (key, value))
    db.commit()


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_visitor_id():
    """Generate a semi-anonymous visitor ID based on IP + session"""
    if 'visitor_id' not in session:
        session['visitor_id'] = uuid.uuid4().hex[:16]
    return session['visitor_id']


# ─── Middleware: Track visits ─────────────────────────
@app.before_request
def track_visit():
    # Skip static files and admin
    if request.path.startswith('/static') or request.path.startswith('/admin'):
        return
    try:
        db = get_db()
        vid = get_visitor_id()
        db.execute(
            'INSERT INTO visits (visitor_id, page, ip_address, user_agent) VALUES (?,?,?,?)',
            (vid, request.path, request.remote_addr, request.headers.get('User-Agent', '')[:200])
        )
        db.commit()
    except Exception:
        pass


# ─── Auth ─────────────────────────────────────────────
def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('is_admin'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated


# ─── Public Routes ────────────────────────────────────
@app.route('/')
def index():
    db = get_db()

    # Get album filter
    album_id = request.args.get('album', 0, type=int)

    if album_id:
        photos = db.execute(
            'SELECT * FROM photos WHERE album_id=? ORDER BY is_favorite DESC, sort_order ASC, created_at DESC',
            (album_id,)
        ).fetchall()
    else:
        photos = db.execute(
            'SELECT * FROM photos ORDER BY is_favorite DESC, sort_order ASC, created_at DESC'
        ).fetchall()

    albums = db.execute('SELECT * FROM albums ORDER BY sort_order ASC, created_at DESC').fetchall()

    # Get reaction counts for each photo
    photo_reactions = {}
    for photo in photos:
        reactions = db.execute(
            'SELECT reaction_type, COUNT(*) as cnt FROM reactions WHERE photo_id=? GROUP BY reaction_type',
            (photo['id'],)
        ).fetchall()
        photo_reactions[photo['id']] = {r['reaction_type']: r['cnt'] for r in reactions}

    # Get current visitor's reactions
    vid = get_visitor_id()
    my_reactions = set()
    rows = db.execute(
        'SELECT photo_id, reaction_type FROM reactions WHERE visitor_id=?', (vid,)
    ).fetchall()
    for r in rows:
        my_reactions.add(f"{r['photo_id']}_{r['reaction_type']}")

    # Cat profile
    profile = db.execute('SELECT * FROM cat_profile WHERE id=1').fetchone()

    # Current mood
    mood = db.execute(
        'SELECT * FROM mood_status WHERE is_active=1 ORDER BY created_at DESC LIMIT 1'
    ).fetchone()

    # Recent guestbook entries
    guestbook = db.execute(
        'SELECT * FROM guestbook WHERE is_approved=1 ORDER BY created_at DESC LIMIT 20'
    ).fetchall()

    # Visit count
    total_visits = db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c']

    return render_template('index.html',
        photos=photos,
        albums=albums,
        photo_reactions=photo_reactions,
        my_reactions=my_reactions,
        profile=profile,
        mood=mood,
        guestbook=guestbook,
        total_visits=total_visits,
        current_album=album_id,
        site_title=get_config('site_title', '油芙芙的小窝'),
        site_subtitle=get_config('site_subtitle'),
        welcome_message=get_config('welcome_message'),
        cat_name=get_config('cat_name', '油芙芙'),
        cat_nickname=get_config('cat_nickname', 'Uff'),
        guestbook_enabled=get_config('guestbook_enabled', '1') == '1',
    )


# ── API: Reactions ──
@app.route('/api/react', methods=['POST'])
def react():
    data = request.get_json()
    photo_id = data.get('photo_id')
    reaction_type = data.get('type')
    vid = get_visitor_id()

    if not photo_id or reaction_type not in ('like', 'heart', 'sparkle', 'fire', 'cute'):
        return jsonify({'error': 'invalid'}), 400

    db = get_db()
    # Toggle reaction
    existing = db.execute(
        'SELECT id FROM reactions WHERE photo_id=? AND reaction_type=? AND visitor_id=?',
        (photo_id, reaction_type, vid)
    ).fetchone()

    if existing:
        db.execute('DELETE FROM reactions WHERE id=?', (existing['id'],))
        action = 'removed'
    else:
        db.execute(
            'INSERT INTO reactions (photo_id, reaction_type, visitor_id) VALUES (?,?,?)',
            (photo_id, reaction_type, vid)
        )
        action = 'added'
    db.commit()

    # Get updated count
    row = db.execute(
        'SELECT COUNT(*) as cnt FROM reactions WHERE photo_id=? AND reaction_type=?',
        (photo_id, reaction_type)
    ).fetchone()

    return jsonify({'action': action, 'count': row['cnt']})


# ── API: Guestbook ──
@app.route('/api/guestbook', methods=['POST'])
def post_guestbook():
    data = request.get_json()
    nickname = (data.get('nickname') or '').strip()
    message = (data.get('message') or '').strip()

    if not nickname or not message:
        return jsonify({'error': '昵称和留言不能为空'}), 400
    if len(nickname) > 20 or len(message) > 500:
        return jsonify({'error': '内容太长了'}), 400

    colors = ['#f472b6', '#8b5cf6', '#06b6d4', '#f59e0b', '#10b981', '#ef4444', '#6366f1']
    color = colors[hash(nickname) % len(colors)]

    db = get_db()
    db.execute(
        'INSERT INTO guestbook (nickname, message, avatar_color) VALUES (?,?,?)',
        (nickname, message, color)
    )
    db.commit()

    return jsonify({'success': True})


# ── API: Gallery data ──
@app.route('/api/photos')
def api_photos():
    db = get_db()
    album_id = request.args.get('album', 0, type=int)
    if album_id:
        photos = db.execute(
            'SELECT * FROM photos WHERE album_id=? ORDER BY is_favorite DESC, sort_order ASC, created_at DESC',
            (album_id,)
        ).fetchall()
    else:
        photos = db.execute(
            'SELECT * FROM photos ORDER BY is_favorite DESC, sort_order ASC, created_at DESC'
        ).fetchall()
    return jsonify([dict(p) for p in photos])


@app.route('/api/stats')
def api_stats():
    db = get_db()
    total_photos = db.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c']
    total_visits = db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c']
    total_reactions = db.execute('SELECT COUNT(*) as c FROM reactions').fetchone()['c']
    total_guestbook = db.execute('SELECT COUNT(*) as c FROM guestbook').fetchone()['c']
    unique_visitors = db.execute('SELECT COUNT(DISTINCT visitor_id) as c FROM visits').fetchone()['c']
    return jsonify({
        'photos': total_photos,
        'visits': total_visits,
        'reactions': total_reactions,
        'guestbook': total_guestbook,
        'unique_visitors': unique_visitors,
    })


# ─── Admin Routes ─────────────────────────────────────
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        password = request.form.get('password', '')
        pw_hash = hashlib.sha256(password.encode()).hexdigest()
        stored_hash = get_config('admin_password_hash')
        if pw_hash == stored_hash:
            session['is_admin'] = True
            return redirect(url_for('admin_dashboard'))
        flash('密码不对哦~', 'error')

    return render_template('admin_login.html',
        site_title=get_config('site_title'),
        cat_name=get_config('cat_name'),
    )


@app.route('/admin/logout')
def admin_logout():
    session.pop('is_admin', None)
    return redirect(url_for('index'))


@app.route('/admin')
@admin_required
def admin_dashboard():
    db = get_db()
    photos = db.execute('SELECT * FROM photos ORDER BY created_at DESC').fetchall()
    albums = db.execute('SELECT * FROM albums ORDER BY sort_order ASC, created_at DESC').fetchall()
    guestbook_entries = db.execute('SELECT * FROM guestbook ORDER BY created_at DESC LIMIT 50').fetchall()
    moods = db.execute('SELECT * FROM mood_status ORDER BY created_at DESC').fetchall()
    profile = db.execute('SELECT * FROM cat_profile WHERE id=1').fetchone()

    total = db.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c']
    favorites = db.execute('SELECT COUNT(*) as c FROM photos WHERE is_favorite=1').fetchone()['c']
    total_visits = db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c']
    unique_visitors = db.execute('SELECT COUNT(DISTINCT visitor_id) as c FROM visits').fetchone()['c']
    total_reactions = db.execute('SELECT COUNT(*) as c FROM reactions').fetchone()['c']
    total_guestbook = db.execute('SELECT COUNT(*) as c FROM guestbook').fetchone()['c']

    # Visit trend (last 7 days)
    visit_trend = db.execute('''
        SELECT date(created_at) as day, COUNT(*) as cnt
        FROM visits WHERE created_at >= datetime('now', '-7 days')
        GROUP BY date(created_at) ORDER BY day
    ''').fetchall()

    return render_template('admin.html',
        photos=photos, albums=albums, guestbook_entries=guestbook_entries,
        moods=moods, profile=profile,
        total=total, favorites=favorites,
        total_visits=total_visits, unique_visitors=unique_visitors,
        total_reactions=total_reactions, total_guestbook=total_guestbook,
        visit_trend=visit_trend,
        site_title=get_config('site_title'),
        cat_name=get_config('cat_name'),
        cat_nickname=get_config('cat_nickname'),
        site_subtitle=get_config('site_subtitle'),
        welcome_message=get_config('welcome_message'),
        bg_music_url=get_config('bg_music_url'),
        theme_color=get_config('theme_color'),
        guestbook_enabled=get_config('guestbook_enabled', '1'),
    )


@app.route('/admin/upload', methods=['POST'])
@admin_required
def admin_upload():
    if 'photos' not in request.files:
        flash('没有选择文件', 'error')
        return redirect(url_for('admin_dashboard'))

    files = request.files.getlist('photos')
    title = request.form.get('title', '')
    description = request.form.get('description', '')
    tags = request.form.get('tags', '')
    album_id = request.form.get('album_id', 0, type=int)
    count = 0

    for file in files:
        if file and file.filename and allowed_file(file.filename):
            ext = file.filename.rsplit('.', 1)[1].lower()
            unique_name = f"{uuid.uuid4().hex[:12]}.{ext}"
            filepath = os.path.join(UPLOAD_FOLDER, unique_name)
            file.save(filepath)

            db = get_db()
            db.execute(
                'INSERT INTO photos (filename, original_name, title, description, tags, album_id) VALUES (?,?,?,?,?,?)',
                (unique_name, file.filename, title, description, tags, album_id)
            )
            db.commit()
            count += 1

    flash(f'成功上传 {count} 张照片！' if count > 0 else '没有有效的图片文件', 'success' if count else 'error')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/photo/<int:photo_id>/update', methods=['POST'])
@admin_required
def admin_update_photo(photo_id):
    title = request.form.get('title', '')
    description = request.form.get('description', '')
    tags = request.form.get('tags', '')
    is_favorite = 1 if request.form.get('is_favorite') else 0
    sort_order = request.form.get('sort_order', 0, type=int)
    album_id = request.form.get('album_id', 0, type=int)

    db = get_db()
    db.execute(
        'UPDATE photos SET title=?, description=?, tags=?, is_favorite=?, sort_order=?, album_id=? WHERE id=?',
        (title, description, tags, is_favorite, sort_order, album_id, photo_id)
    )
    db.commit()
    flash('照片信息已更新', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/photo/<int:photo_id>/delete', methods=['POST'])
@admin_required
def admin_delete_photo(photo_id):
    db = get_db()
    photo = db.execute('SELECT filename FROM photos WHERE id=?', (photo_id,)).fetchone()
    if photo:
        filepath = os.path.join(UPLOAD_FOLDER, photo['filename'])
        if os.path.exists(filepath):
            os.remove(filepath)
        db.execute('DELETE FROM photos WHERE id=?', (photo_id,))
        db.commit()
        flash('照片已删除', 'success')
    return redirect(url_for('admin_dashboard'))


# ── Admin: Albums ──
@app.route('/admin/album/create', methods=['POST'])
@admin_required
def admin_create_album():
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '')
    if not name:
        flash('相册名称不能为空', 'error')
        return redirect(url_for('admin_dashboard'))
    db = get_db()
    db.execute('INSERT INTO albums (name, description) VALUES (?,?)', (name, description))
    db.commit()
    flash(f'相册 "{name}" 创建成功', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/album/<int:album_id>/delete', methods=['POST'])
@admin_required
def admin_delete_album(album_id):
    db = get_db()
    db.execute('UPDATE photos SET album_id=0 WHERE album_id=?', (album_id,))
    db.execute('DELETE FROM albums WHERE id=?', (album_id,))
    db.commit()
    flash('相册已删除', 'success')
    return redirect(url_for('admin_dashboard'))


# ── Admin: Guestbook ──
@app.route('/admin/guestbook/<int:entry_id>/delete', methods=['POST'])
@admin_required
def admin_delete_guestbook(entry_id):
    db = get_db()
    db.execute('DELETE FROM guestbook WHERE id=?', (entry_id,))
    db.commit()
    flash('留言已删除', 'success')
    return redirect(url_for('admin_dashboard'))


# ── Admin: Cat Profile ──
@app.route('/admin/profile', methods=['POST'])
@admin_required
def admin_update_profile():
    fields = ['name', 'nickname', 'breed', 'birthday', 'gender', 'color',
              'personality', 'likes', 'dislikes', 'bio', 'fun_facts']
    db = get_db()
    sets = []
    vals = []
    for f in fields:
        val = request.form.get(f, '')
        sets.append(f'{f}=?')
        vals.append(val)
    db.execute(f'UPDATE cat_profile SET {", ".join(sets)} WHERE id=1', vals)
    db.commit()
    flash('猫咪档案已更新', 'success')
    return redirect(url_for('admin_dashboard'))


# ── Admin: Moods ──
@app.route('/admin/mood/add', methods=['POST'])
@admin_required
def admin_add_mood():
    emoji = request.form.get('emoji', '').strip()
    text = request.form.get('text', '').strip()
    if not emoji or not text:
        flash('表情和文字不能为空', 'error')
        return redirect(url_for('admin_dashboard'))
    db = get_db()
    # Deactivate all others, activate this one
    db.execute('UPDATE mood_status SET is_active=0')
    db.execute('INSERT INTO mood_status (emoji, text, is_active) VALUES (?,?,1)', (emoji, text))
    db.commit()
    flash('心情已更新', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mood/<int:mood_id>/activate', methods=['POST'])
@admin_required
def admin_activate_mood(mood_id):
    db = get_db()
    db.execute('UPDATE mood_status SET is_active=0')
    db.execute('UPDATE mood_status SET is_active=1 WHERE id=?', (mood_id,))
    db.commit()
    flash('心情已切换', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mood/<int:mood_id>/delete', methods=['POST'])
@admin_required
def admin_delete_mood(mood_id):
    db = get_db()
    db.execute('DELETE FROM mood_status WHERE id=?', (mood_id,))
    db.commit()
    flash('心情已删除', 'success')
    return redirect(url_for('admin_dashboard'))


# ── Admin: Settings ──
@app.route('/admin/settings', methods=['POST'])
@admin_required
def admin_settings():
    fields = ['site_title', 'site_subtitle', 'welcome_message', 'cat_name',
              'cat_nickname', 'bg_music_url', 'theme_color']
    for f in fields:
        val = request.form.get(f)
        if val is not None:
            set_config(f, val)

    set_config('guestbook_enabled', '1' if request.form.get('guestbook_enabled') else '0')

    new_pw = request.form.get('new_password', '').strip()
    if new_pw:
        set_config('admin_password_hash', hashlib.sha256(new_pw.encode()).hexdigest())
        flash('密码已修改！请记住新密码', 'success')

    flash('网站设置已保存', 'success')
    return redirect(url_for('admin_dashboard'))


# ─── Error Handlers ───────────────────────────────────
@app.errorhandler(413)
def too_large(e):
    flash('文件太大了，最大支持 16MB', 'error')
    return redirect(url_for('admin_dashboard'))


# ─── Run ──────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    print("\n" + "=" * 50)
    print("  🐱 油芙芙 (Uff) 猫咪网站 v2 已启动！")
    print("=" * 50)
    print(f"  📸 前台展示: http://localhost:5000")
    print(f"  🔧 后台管理: http://localhost:5000/admin")
    print(f"  🔑 默认密码: {ADMIN_PASSWORD}")
    print("=" * 50 + "\n")
    app.run(host='0.0.0.0', port=5000, debug=True)
