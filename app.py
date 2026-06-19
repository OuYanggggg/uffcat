"""
油芙芙 (Uff) 猫咪展示网站 v3
全部功能: 照片展示、猫咪档案、留言板、表情反应、幻灯片、相册分类、访客统计、暗色模式、
生日倒计时、成长记录、成就徽章、照片排行、标签云、猫咪日记、随机照片、今日最佳、
时间轴视图、照片评论/弹幕、背景音乐播放器、照片滤镜
"""
import os, sqlite3, uuid, hashlib, secrets, json, random as rng
from datetime import datetime, date
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, jsonify, session, g
)
from werkzeug.utils import secure_filename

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

# ─── DB Helpers ───────────────────────────────────────
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db: db.close()

def get_config(key, default=''):
    db = get_db()
    r = db.execute('SELECT value FROM site_config WHERE key=?', (key,)).fetchone()
    return r['value'] if r else default

def set_config(key, value):
    db = get_db()
    db.execute('INSERT OR REPLACE INTO site_config (key, value) VALUES (?,?)', (key, value))
    db.commit()

def allowed_file(fn):
    return '.' in fn and fn.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_visitor_id():
    if 'visitor_id' not in session:
        session['visitor_id'] = uuid.uuid4().hex[:16]
    return session['visitor_id']

# ─── Init DB ──────────────────────────────────────────
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS albums (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, description TEXT DEFAULT '',
            cover_photo_id INTEGER, sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL, original_name TEXT,
            title TEXT DEFAULT '', description TEXT DEFAULT '',
            tags TEXT DEFAULT '', album_id INTEGER DEFAULT 0,
            is_favorite INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0,
            taken_at TEXT DEFAULT '', filter_name TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS reactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_id INTEGER NOT NULL, reaction_type TEXT NOT NULL,
            visitor_id TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (photo_id) REFERENCES photos(id) ON DELETE CASCADE,
            UNIQUE(photo_id, reaction_type, visitor_id)
        );
        CREATE TABLE IF NOT EXISTS photo_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_id INTEGER NOT NULL, nickname TEXT NOT NULL,
            comment TEXT NOT NULL, is_danmaku INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (photo_id) REFERENCES photos(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS guestbook (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nickname TEXT NOT NULL, message TEXT NOT NULL,
            avatar_color TEXT DEFAULT '#f472b6', is_approved INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS cat_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            name TEXT DEFAULT '油芙芙', nickname TEXT DEFAULT 'Uff',
            breed TEXT DEFAULT '', birthday TEXT DEFAULT '',
            gender TEXT DEFAULT '', color TEXT DEFAULT '',
            personality TEXT DEFAULT '', likes TEXT DEFAULT '',
            dislikes TEXT DEFAULT '', bio TEXT DEFAULT '', fun_facts TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS mood_status (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emoji TEXT NOT NULL, text TEXT NOT NULL,
            is_active INTEGER DEFAULT 1, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS visits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_id TEXT, page TEXT DEFAULT '/',
            ip_address TEXT, user_agent TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS site_config (
            key TEXT PRIMARY KEY, value TEXT
        );
        CREATE TABLE IF NOT EXISTS diary_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL, content TEXT NOT NULL,
            mood_emoji TEXT DEFAULT '😸', weather TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS growth_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            record_date TEXT NOT NULL, weight REAL,
            length REAL, note TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS achievements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
            description TEXT NOT NULL, icon TEXT DEFAULT '🏆',
            unlocked_at TIMESTAMP, auto_check TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS photo_of_day (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_id INTEGER NOT NULL, show_date TEXT NOT NULL UNIQUE,
            FOREIGN KEY (photo_id) REFERENCES photos(id) ON DELETE CASCADE
        );
    ''')

    defaults = {
        'site_title': '油芙芙的小窝', 'site_subtitle': 'Uff · 世界上最可爱的小猫咪',
        'welcome_message': '欢迎来到油芙芙的专属小窝 🐱',
        'cat_name': '油芙芙', 'cat_nickname': 'Uff',
        'admin_password_hash': hashlib.sha256(ADMIN_PASSWORD.encode()).hexdigest(),
        'bg_music_url': '', 'theme_color': '#f472b6',
        'guestbook_enabled': '1', 'danmaku_enabled': '1',
    }
    for k, v in defaults.items():
        conn.execute('INSERT OR IGNORE INTO site_config (key, value) VALUES (?,?)', (k, v))

    conn.execute('''INSERT OR IGNORE INTO cat_profile (id, name, nickname, bio, personality, likes, dislikes)
        VALUES (1, '油芙芙', 'Uff', '我是世界上最可爱的小猫咪~', '温柔、粘人、爱撒娇', '被摸头、小鱼干、晒太阳', '洗澡、剪指甲')''')

    default_moods = [('😴','正在睡觉觉'),('🐾','在屋里跑酷'),('🍤','等小鱼干投喂'),('😸','心情超好！'),('🙀','被吓到了...'),('🥰','在撒娇中~')]
    for emoji, text in default_moods:
        conn.execute('INSERT OR IGNORE INTO mood_status (emoji, text) SELECT ?,? WHERE NOT EXISTS (SELECT 1 FROM mood_status WHERE emoji=? AND text=?)', (emoji, text, emoji, text))

    default_achievements = [
        ('first_photo', '第一张照片', '上传了第一张照片', '📸', 'photos>=1'),
        ('ten_photos', '小有成就', '上传了10张照片', '🌟', 'photos>=10'),
        ('fifty_photos', '相册达人', '上传了50张照片', '💎', 'photos>=50'),
        ('first_reaction', '初次心动', '获得了第一个反应', '💖', 'reactions>=1'),
        ('hundred_reactions', '人气猫咪', '获得了100个反应', '🔥', 'reactions>=100'),
        ('first_guest', '第一位访客', '第一位访客留言', '👋', 'guestbook>=1'),
        ('ten_guests', '交友广泛', '收到10条留言', '🎉', 'guestbook>=10'),
        ('first_diary', '日记开篇', '写了第一篇日记', '📖', 'diary>=1'),
    ]
    for key, title, desc, icon, check in default_achievements:
        conn.execute('INSERT OR IGNORE INTO achievements (key, title, description, icon, auto_check) VALUES (?,?,?,?,?)', (key, title, desc, icon, check))

    conn.commit()
    conn.close()

# ─── Achievement checker ──────────────────────────────
def check_achievements():
    db = get_db()
    stats = {
        'photos': db.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c'],
        'reactions': db.execute('SELECT COUNT(*) as c FROM reactions').fetchone()['c'],
        'guestbook': db.execute('SELECT COUNT(*) as c FROM guestbook').fetchone()['c'],
        'diary': db.execute('SELECT COUNT(*) as c FROM diary_entries').fetchone()['c'],
    }
    locked = db.execute('SELECT * FROM achievements WHERE unlocked_at IS NULL').fetchall()
    newly = []
    for ach in locked:
        check = ach['auto_check']
        if check and '>=' in check:
            key, val = check.split('>=')
            if stats.get(key.strip(), 0) >= int(val.strip()):
                db.execute('UPDATE achievements SET unlocked_at=CURRENT_TIMESTAMP WHERE id=?', (ach['id'],))
                newly.append(dict(ach))
    db.commit()
    return newly

# ─── Visit tracking ───────────────────────────────────
@app.before_request
def track_visit():
    if request.path.startswith('/static') or request.path.startswith('/admin') or request.path.startswith('/api'):
        return
    try:
        db = get_db()
        db.execute('INSERT INTO visits (visitor_id, page, ip_address, user_agent) VALUES (?,?,?,?)',
                   (get_visitor_id(), request.path, request.remote_addr, request.headers.get('User-Agent','')[:200]))
        db.commit()
    except: pass

# ─── Auth ─────────────────────────────────────────────
def admin_required(f):
    @wraps(f)
    def dec(*a, **kw):
        if not session.get('is_admin'): return redirect(url_for('admin_login'))
        return f(*a, **kw)
    return dec

# ─── Public Routes ────────────────────────────────────
@app.route('/')
def index():
    db = get_db()
    album_id = request.args.get('album', 0, type=int)
    view = request.args.get('view', 'grid')  # grid / timeline

    if album_id:
        photos = db.execute('SELECT * FROM photos WHERE album_id=? ORDER BY is_favorite DESC, sort_order ASC, created_at DESC', (album_id,)).fetchall()
    else:
        photos = db.execute('SELECT * FROM photos ORDER BY is_favorite DESC, sort_order ASC, created_at DESC').fetchall()

    albums = db.execute('SELECT * FROM albums ORDER BY sort_order ASC').fetchall()

    # Reactions
    photo_reactions = {}
    for p in photos:
        rx = db.execute('SELECT reaction_type, COUNT(*) as cnt FROM reactions WHERE photo_id=? GROUP BY reaction_type', (p['id'],)).fetchall()
        photo_reactions[p['id']] = {r['reaction_type']: r['cnt'] for r in rx}

    vid = get_visitor_id()
    my_reactions = set()
    for r in db.execute('SELECT photo_id, reaction_type FROM reactions WHERE visitor_id=?', (vid,)).fetchall():
        my_reactions.add(f"{r['photo_id']}_{r['reaction_type']}")

    profile = db.execute('SELECT * FROM cat_profile WHERE id=1').fetchone()
    mood = db.execute('SELECT * FROM mood_status WHERE is_active=1 ORDER BY created_at DESC LIMIT 1').fetchone()
    guestbook = db.execute('SELECT * FROM guestbook WHERE is_approved=1 ORDER BY created_at DESC LIMIT 30').fetchall()
    total_visits = db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c']

    # Diary
    diaries = db.execute('SELECT * FROM diary_entries ORDER BY created_at DESC LIMIT 20').fetchall()

    # Growth
    growth = db.execute('SELECT * FROM growth_records ORDER BY record_date ASC').fetchall()

    # Achievements
    achievements = db.execute('SELECT * FROM achievements ORDER BY unlocked_at DESC NULLS LAST, id ASC').fetchall()
    unlocked_count = db.execute('SELECT COUNT(*) as c FROM achievements WHERE unlocked_at IS NOT NULL').fetchone()['c']

    # Popular photos (top 10 by reaction count)
    popular = db.execute('''
        SELECT p.*, COUNT(r.id) as react_count FROM photos p
        LEFT JOIN reactions r ON r.photo_id = p.id
        GROUP BY p.id ORDER BY react_count DESC LIMIT 10
    ''').fetchall()

    # Tag cloud
    all_tags = []
    for p in db.execute('SELECT tags FROM photos WHERE tags != ""').fetchall():
        for t in p['tags'].split(','):
            t = t.strip()
            if t: all_tags.append(t)
    tag_counts = {}
    for t in all_tags:
        tag_counts[t] = tag_counts.get(t, 0) + 1

    # Photo of the day
    today_str = date.today().isoformat()
    potd = db.execute('''
        SELECT p.* FROM photo_of_day pd JOIN photos p ON pd.photo_id = p.id
        WHERE pd.show_date = ?
    ''', (today_str,)).fetchone()
    if not potd:
        favs = db.execute('SELECT * FROM photos WHERE is_favorite=1').fetchall()
        pool = favs if favs else list(photos)
        if pool:
            chosen = rng.choice(pool)
            db.execute('INSERT OR IGNORE INTO photo_of_day (photo_id, show_date) VALUES (?,?)', (chosen['id'], today_str))
            db.commit()
            potd = chosen

    # Photo comments (for danmaku)
    photo_comments = {}
    if get_config('danmaku_enabled', '1') == '1':
        for p in photos:
            cms = db.execute('SELECT * FROM photo_comments WHERE photo_id=? ORDER BY created_at DESC LIMIT 20', (p['id'],)).fetchall()
            if cms:
                photo_comments[p['id']] = [dict(c) for c in cms]

    return render_template('index.html',
        photos=photos, albums=albums, photo_reactions=photo_reactions,
        my_reactions=my_reactions, profile=profile, mood=mood,
        guestbook=guestbook, total_visits=total_visits,
        current_album=album_id, view=view,
        diaries=diaries, growth=growth,
        achievements=achievements, unlocked_count=unlocked_count,
        popular=popular, tag_counts=tag_counts,
        potd=potd, photo_comments=photo_comments,
        site_title=get_config('site_title'), site_subtitle=get_config('site_subtitle'),
        welcome_message=get_config('welcome_message'),
        cat_name=get_config('cat_name'), cat_nickname=get_config('cat_nickname'),
        guestbook_enabled=get_config('guestbook_enabled','1')=='1',
        danmaku_enabled=get_config('danmaku_enabled','1')=='1',
        bg_music_url=get_config('bg_music_url'),
    )

# ─── APIs ─────────────────────────────────────────────
@app.route('/api/react', methods=['POST'])
def react():
    data = request.get_json()
    pid, rtype = data.get('photo_id'), data.get('type')
    vid = get_visitor_id()
    if not pid or rtype not in ('like','heart','sparkle','fire','cute'):
        return jsonify({'error':'invalid'}), 400
    db = get_db()
    ex = db.execute('SELECT id FROM reactions WHERE photo_id=? AND reaction_type=? AND visitor_id=?', (pid, rtype, vid)).fetchone()
    if ex:
        db.execute('DELETE FROM reactions WHERE id=?', (ex['id'],))
        action = 'removed'
    else:
        db.execute('INSERT INTO reactions (photo_id, reaction_type, visitor_id) VALUES (?,?,?)', (pid, rtype, vid))
        action = 'added'
    db.commit()
    check_achievements()
    cnt = db.execute('SELECT COUNT(*) as c FROM reactions WHERE photo_id=? AND reaction_type=?', (pid, rtype)).fetchone()['c']
    return jsonify({'action': action, 'count': cnt})

@app.route('/api/comment', methods=['POST'])
def post_comment():
    data = request.get_json()
    pid = data.get('photo_id')
    nick = (data.get('nickname') or '').strip()[:20]
    text = (data.get('comment') or '').strip()[:200]
    is_danmaku = 1 if data.get('is_danmaku') else 0
    if not pid or not nick or not text:
        return jsonify({'error': '内容不能为空'}), 400
    db = get_db()
    db.execute('INSERT INTO photo_comments (photo_id, nickname, comment, is_danmaku) VALUES (?,?,?,?)', (pid, nick, text, is_danmaku))
    db.commit()
    return jsonify({'success': True})

@app.route('/api/comments/<int:pid>')
def get_comments(pid):
    db = get_db()
    rows = db.execute('SELECT * FROM photo_comments WHERE photo_id=? ORDER BY created_at DESC LIMIT 50', (pid,)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route('/api/random-photo')
def random_photo():
    db = get_db()
    photos = db.execute('SELECT id, filename, title FROM photos').fetchall()
    if not photos: return jsonify({'error': 'no photos'}), 404
    p = rng.choice(photos)
    return jsonify({'id': p['id'], 'filename': p['filename'], 'title': p['title'] or '一只可爱的小猫咪'})

@app.route('/api/guestbook', methods=['POST'])
def post_guestbook():
    data = request.get_json()
    nick = (data.get('nickname') or '').strip()
    msg = (data.get('message') or '').strip()
    if not nick or not msg: return jsonify({'error': '昵称和留言不能为空'}), 400
    if len(nick) > 20 or len(msg) > 500: return jsonify({'error': '内容太长了'}), 400
    colors = ['#f472b6','#8b5cf6','#06b6d4','#f59e0b','#10b981','#ef4444','#6366f1']
    db = get_db()
    db.execute('INSERT INTO guestbook (nickname, message, avatar_color) VALUES (?,?,?)', (nick, msg, colors[hash(nick) % len(colors)]))
    db.commit()
    check_achievements()
    return jsonify({'success': True})

@app.route('/api/photos')
def api_photos():
    db = get_db()
    album_id = request.args.get('album', 0, type=int)
    if album_id:
        photos = db.execute('SELECT * FROM photos WHERE album_id=? ORDER BY is_favorite DESC, sort_order ASC, created_at DESC', (album_id,)).fetchall()
    else:
        photos = db.execute('SELECT * FROM photos ORDER BY is_favorite DESC, sort_order ASC, created_at DESC').fetchall()
    return jsonify([dict(p) for p in photos])

@app.route('/api/stats')
def api_stats():
    db = get_db()
    return jsonify({
        'photos': db.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c'],
        'visits': db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c'],
        'reactions': db.execute('SELECT COUNT(*) as c FROM reactions').fetchone()['c'],
        'guestbook': db.execute('SELECT COUNT(*) as c FROM guestbook').fetchone()['c'],
        'unique_visitors': db.execute('SELECT COUNT(DISTINCT visitor_id) as c FROM visits').fetchone()['c'],
    })

# ─── Admin Routes ─────────────────────────────────────
@app.route('/admin/login', methods=['GET','POST'])
def admin_login():
    if request.method == 'POST':
        pw = request.form.get('password','')
        if hashlib.sha256(pw.encode()).hexdigest() == get_config('admin_password_hash'):
            session['is_admin'] = True
            return redirect(url_for('admin_dashboard'))
        flash('密码不对哦~', 'error')
    return render_template('admin_login.html', site_title=get_config('site_title'), cat_name=get_config('cat_name'))

@app.route('/admin/logout')
def admin_logout():
    session.pop('is_admin', None)
    return redirect(url_for('index'))

@app.route('/admin')
@admin_required
def admin_dashboard():
    db = get_db()
    photos = db.execute('SELECT * FROM photos ORDER BY created_at DESC').fetchall()
    albums = db.execute('SELECT * FROM albums ORDER BY sort_order ASC').fetchall()
    guestbook_entries = db.execute('SELECT * FROM guestbook ORDER BY created_at DESC LIMIT 50').fetchall()
    moods = db.execute('SELECT * FROM mood_status ORDER BY created_at DESC').fetchall()
    profile = db.execute('SELECT * FROM cat_profile WHERE id=1').fetchone()
    diaries = db.execute('SELECT * FROM diary_entries ORDER BY created_at DESC LIMIT 30').fetchall()
    growth = db.execute('SELECT * FROM growth_records ORDER BY record_date DESC LIMIT 30').fetchall()
    achievements = db.execute('SELECT * FROM achievements ORDER BY id ASC').fetchall()
    comments = db.execute('SELECT pc.*, p.title as photo_title FROM photo_comments pc LEFT JOIN photos p ON pc.photo_id=p.id ORDER BY pc.created_at DESC LIMIT 30').fetchall()

    return render_template('admin.html',
        photos=photos, albums=albums, guestbook_entries=guestbook_entries,
        moods=moods, profile=profile, diaries=diaries, growth=growth,
        achievements=achievements, comments=comments,
        total=db.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c'],
        favorites=db.execute('SELECT COUNT(*) as c FROM photos WHERE is_favorite=1').fetchone()['c'],
        total_visits=db.execute('SELECT COUNT(*) as c FROM visits').fetchone()['c'],
        unique_visitors=db.execute('SELECT COUNT(DISTINCT visitor_id) as c FROM visits').fetchone()['c'],
        total_reactions=db.execute('SELECT COUNT(*) as c FROM reactions').fetchone()['c'],
        total_guestbook=db.execute('SELECT COUNT(*) as c FROM guestbook').fetchone()['c'],
        site_title=get_config('site_title'), cat_name=get_config('cat_name'),
        cat_nickname=get_config('cat_nickname'), site_subtitle=get_config('site_subtitle'),
        welcome_message=get_config('welcome_message'), bg_music_url=get_config('bg_music_url'),
        theme_color=get_config('theme_color'), guestbook_enabled=get_config('guestbook_enabled','1'),
        danmaku_enabled=get_config('danmaku_enabled','1'),
    )

@app.route('/admin/upload', methods=['POST'])
@admin_required
def admin_upload():
    if 'photos' not in request.files:
        flash('没有选择文件', 'error'); return redirect(url_for('admin_dashboard'))
    files = request.files.getlist('photos')
    title = request.form.get('title','')
    desc = request.form.get('description','')
    tags = request.form.get('tags','')
    album_id = request.form.get('album_id', 0, type=int)
    filter_name = request.form.get('filter_name','')
    count = 0
    for f in files:
        if f and f.filename and allowed_file(f.filename):
            ext = f.filename.rsplit('.',1)[1].lower()
            name = f"{uuid.uuid4().hex[:12]}.{ext}"
            f.save(os.path.join(UPLOAD_FOLDER, name))
            db = get_db()
            db.execute('INSERT INTO photos (filename,original_name,title,description,tags,album_id,filter_name) VALUES (?,?,?,?,?,?,?)',
                       (name, f.filename, title, desc, tags, album_id, filter_name))
            db.commit()
            count += 1
    if count: check_achievements()
    flash(f'成功上传 {count} 张照片！' if count else '没有有效的图片文件', 'success' if count else 'error')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/photo/<int:pid>/update', methods=['POST'])
@admin_required
def admin_update_photo(pid):
    db = get_db()
    db.execute('UPDATE photos SET title=?, description=?, tags=?, is_favorite=?, sort_order=?, album_id=?, filter_name=? WHERE id=?',
               (request.form.get('title',''), request.form.get('description',''), request.form.get('tags',''),
                1 if request.form.get('is_favorite') else 0, request.form.get('sort_order',0,type=int),
                request.form.get('album_id',0,type=int), request.form.get('filter_name',''), pid))
    db.commit()
    flash('照片已更新', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/photo/<int:pid>/delete', methods=['POST'])
@admin_required
def admin_delete_photo(pid):
    db = get_db()
    p = db.execute('SELECT filename FROM photos WHERE id=?', (pid,)).fetchone()
    if p:
        fp = os.path.join(UPLOAD_FOLDER, p['filename'])
        if os.path.exists(fp): os.remove(fp)
        db.execute('DELETE FROM photos WHERE id=?', (pid,))
        db.commit()
        flash('照片已删除', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/album/create', methods=['POST'])
@admin_required
def admin_create_album():
    name = request.form.get('name','').strip()
    if not name: flash('相册名称不能为空', 'error'); return redirect(url_for('admin_dashboard'))
    db = get_db()
    db.execute('INSERT INTO albums (name, description) VALUES (?,?)', (name, request.form.get('description','')))
    db.commit()
    flash(f'相册 "{name}" 创建成功', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/album/<int:aid>/delete', methods=['POST'])
@admin_required
def admin_delete_album(aid):
    db = get_db()
    db.execute('UPDATE photos SET album_id=0 WHERE album_id=?', (aid,))
    db.execute('DELETE FROM albums WHERE id=?', (aid,))
    db.commit()
    flash('相册已删除', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/guestbook/<int:eid>/delete', methods=['POST'])
@admin_required
def admin_delete_guestbook(eid):
    db = get_db(); db.execute('DELETE FROM guestbook WHERE id=?', (eid,)); db.commit()
    flash('留言已删除', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/comment/<int:cid>/delete', methods=['POST'])
@admin_required
def admin_delete_comment(cid):
    db = get_db(); db.execute('DELETE FROM photo_comments WHERE id=?', (cid,)); db.commit()
    flash('评论已删除', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/profile', methods=['POST'])
@admin_required
def admin_update_profile():
    fields = ['name','nickname','breed','birthday','gender','color','personality','likes','dislikes','bio','fun_facts']
    db = get_db()
    sets, vals = [], []
    for f in fields:
        sets.append(f'{f}=?'); vals.append(request.form.get(f,''))
    db.execute(f'UPDATE cat_profile SET {", ".join(sets)} WHERE id=1', vals)
    db.commit()
    flash('猫咪档案已更新', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/mood/add', methods=['POST'])
@admin_required
def admin_add_mood():
    emoji, text = request.form.get('emoji','').strip(), request.form.get('text','').strip()
    if not emoji or not text: flash('表情和文字不能为空','error'); return redirect(url_for('admin_dashboard'))
    db = get_db()
    db.execute('UPDATE mood_status SET is_active=0')
    db.execute('INSERT INTO mood_status (emoji, text, is_active) VALUES (?,?,1)', (emoji, text))
    db.commit()
    flash('心情已更新', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/mood/<int:mid>/activate', methods=['POST'])
@admin_required
def admin_activate_mood(mid):
    db = get_db(); db.execute('UPDATE mood_status SET is_active=0'); db.execute('UPDATE mood_status SET is_active=1 WHERE id=?', (mid,)); db.commit()
    flash('心情已切换', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/mood/<int:mid>/delete', methods=['POST'])
@admin_required
def admin_delete_mood(mid):
    db = get_db(); db.execute('DELETE FROM mood_status WHERE id=?', (mid,)); db.commit()
    flash('心情已删除', 'success'); return redirect(url_for('admin_dashboard'))

# Diary CRUD
@app.route('/admin/diary/add', methods=['POST'])
@admin_required
def admin_add_diary():
    db = get_db()
    db.execute('INSERT INTO diary_entries (title, content, mood_emoji, weather) VALUES (?,?,?,?)',
               (request.form.get('title','').strip(), request.form.get('content','').strip(),
                request.form.get('mood_emoji','😸'), request.form.get('weather','')))
    db.commit()
    flash('日记已添加', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/diary/<int:did>/delete', methods=['POST'])
@admin_required
def admin_delete_diary(did):
    db = get_db(); db.execute('DELETE FROM diary_entries WHERE id=?', (did,)); db.commit()
    flash('日记已删除', 'success'); return redirect(url_for('admin_dashboard'))

# Growth CRUD
@app.route('/admin/growth/add', methods=['POST'])
@admin_required
def admin_add_growth():
    db = get_db()
    db.execute('INSERT INTO growth_records (record_date, weight, length, note) VALUES (?,?,?,?)',
               (request.form.get('record_date',''), request.form.get('weight',0,type=float),
                request.form.get('length',0,type=float), request.form.get('note','')))
    db.commit()
    flash('成长记录已添加', 'success'); return redirect(url_for('admin_dashboard'))

@app.route('/admin/growth/<int:gid>/delete', methods=['POST'])
@admin_required
def admin_delete_growth(gid):
    db = get_db(); db.execute('DELETE FROM growth_records WHERE id=?', (gid,)); db.commit()
    flash('记录已删除', 'success'); return redirect(url_for('admin_dashboard'))

# Achievements reset
@app.route('/admin/achievement/<int:aid>/reset', methods=['POST'])
@admin_required
def admin_reset_achievement(aid):
    db = get_db(); db.execute('UPDATE achievements SET unlocked_at=NULL WHERE id=?', (aid,)); db.commit()
    flash('成就已重置', 'success'); return redirect(url_for('admin_dashboard'))

# Photo of day force set
@app.route('/admin/potd/set', methods=['POST'])
@admin_required
def admin_set_potd():
    pid = request.form.get('photo_id', 0, type=int)
    show_date = request.form.get('show_date', date.today().isoformat())
    if pid:
        db = get_db()
        db.execute('INSERT OR REPLACE INTO photo_of_day (photo_id, show_date) VALUES (?,?)', (pid, show_date))
        db.commit()
        flash('今日最佳已设置', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/settings', methods=['POST'])
@admin_required
def admin_settings():
    for f in ['site_title','site_subtitle','welcome_message','cat_name','cat_nickname','bg_music_url','theme_color']:
        v = request.form.get(f)
        if v is not None: set_config(f, v)
    set_config('guestbook_enabled', '1' if request.form.get('guestbook_enabled') else '0')
    set_config('danmaku_enabled', '1' if request.form.get('danmaku_enabled') else '0')
    new_pw = request.form.get('new_password','').strip()
    if new_pw:
        set_config('admin_password_hash', hashlib.sha256(new_pw.encode()).hexdigest())
        flash('密码已修改！', 'success')
    flash('设置已保存', 'success'); return redirect(url_for('admin_dashboard'))

@app.errorhandler(413)
def too_large(e):
    flash('文件太大了，最大 16MB', 'error'); return redirect(url_for('admin_dashboard'))

# ─── Run ──────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    print("\n" + "=" * 50)
    print("  🐱 油芙芙 (Uff) 猫咪网站 v3 已启动！")
    print("=" * 50)
    print(f"  📸 前台展示: http://localhost:5000")
    print(f"  🔧 后台管理: http://localhost:5000/admin")
    print(f"  🔑 默认密码: {ADMIN_PASSWORD}")
    print("=" * 50 + "\n")
    app.run(host='0.0.0.0', port=5000, debug=True)
