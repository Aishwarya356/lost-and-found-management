from flask import Flask, render_template, request, redirect, url_for, flash, session, send_from_directory
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3
import os
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-this'

# Use absolute path so uploads always save/load from the right place
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5MB max

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# ─── Database ─────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect('database.db')
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            email TEXT NOT NULL,
            role TEXT DEFAULT 'student'
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS lost_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            description TEXT,
            location TEXT,
            date_lost TEXT,
            category TEXT,
            image_path TEXT,
            status TEXT DEFAULT 'open',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS found_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            description TEXT,
            location_found TEXT,
            date_found TEXT,
            category TEXT,
            image_path TEXT,
            status TEXT DEFAULT 'unclaimed',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            claimant_id INTEGER NOT NULL,
            found_item_id INTEGER NOT NULL,
            message TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (claimant_id) REFERENCES users(id),
            FOREIGN KEY (found_item_id) REFERENCES found_items(id)
        )
    ''')
    # Seed an admin user
    try:
        c.execute("INSERT INTO users (username, password, email, role) VALUES (?, ?, ?, ?)",
                  ('admin', generate_password_hash('admin123'), 'admin@college.edu', 'admin'))
    except sqlite3.IntegrityError:
        pass
    conn.commit()
    conn.close()

# ─── Auth ──────────────────────────────────────────────────────────────────────

class User(UserMixin):
    def __init__(self, id, username, role):
        self.id = id
        self.username = username
        self.role = role

@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    conn.close()
    if user:
        return User(user['id'], user['username'], user['role'])
    return None

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# ─── Serve uploaded images ────────────────────────────────────────────────────

@app.route('/uploads/<filename>')
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            login_user(User(user['id'], user['username'], user['role']))
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        hashed = generate_password_hash(password)
        try:
            conn = get_db()
            conn.execute('INSERT INTO users (username, email, password) VALUES (?, ?, ?)',
                         (username, email, hashed))
            conn.commit()
            conn.close()
            flash('Account created! Please log in.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username already exists.', 'error')
    return render_template('login.html', register=True)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db()
    lost_count = conn.execute("SELECT COUNT(*) FROM lost_items WHERE status='open'").fetchone()[0]
    found_count = conn.execute("SELECT COUNT(*) FROM found_items WHERE status='unclaimed'").fetchone()[0]
    claimed_count = conn.execute("SELECT COUNT(*) FROM found_items WHERE status='claimed'").fetchone()[0]
    recent_lost = conn.execute(
        "SELECT l.*, u.username FROM lost_items l JOIN users u ON l.user_id=u.id ORDER BY l.created_at DESC LIMIT 5"
    ).fetchall()
    recent_found = conn.execute(
        "SELECT f.*, u.username FROM found_items f JOIN users u ON f.user_id=u.id ORDER BY f.created_at DESC LIMIT 5"
    ).fetchall()
    conn.close()
    return render_template('dashboard.html',
                           lost_count=lost_count,
                           found_count=found_count,
                           claimed_count=claimed_count,
                           recent_lost=recent_lost,
                           recent_found=recent_found)

@app.route('/report_lost', methods=['GET', 'POST'])
@login_required
def report_lost():
    if request.method == 'POST':
        item_name = request.form['item_name']
        description = request.form['description']
        location = request.form['location']
        date_lost = request.form['date_lost']
        category = request.form['category']
        image_path = None
        file = request.files.get('image')
        if file and allowed_file(file.filename):
            filename = secure_filename(f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            image_path = filename
        conn = get_db()
        conn.execute(
            'INSERT INTO lost_items (user_id, item_name, description, location, date_lost, category, image_path) VALUES (?,?,?,?,?,?,?)',
            (current_user.id, item_name, description, location, date_lost, category, image_path)
        )
        conn.commit()
        conn.close()
        flash('Lost item reported successfully!', 'success')
        return redirect(url_for('dashboard'))
    return render_template('report_lost.html')

@app.route('/report_found', methods=['GET', 'POST'])
@login_required
def report_found():
    if request.method == 'POST':
        item_name = request.form['item_name']
        description = request.form['description']
        location_found = request.form['location_found']
        date_found = request.form['date_found']
        category = request.form['category']
        image_path = None
        file = request.files.get('image')
        if file and allowed_file(file.filename):
            filename = secure_filename(f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            image_path = filename
        conn = get_db()
        conn.execute(
            'INSERT INTO found_items (user_id, item_name, description, location_found, date_found, category, image_path) VALUES (?,?,?,?,?,?,?)',
            (current_user.id, item_name, description, location_found, date_found, category, image_path)
        )
        conn.commit()
        conn.close()
        flash('Found item reported successfully!', 'success')
        return redirect(url_for('dashboard'))
    return render_template('report_found.html')

@app.route('/search')
@login_required
def search():
    query = request.args.get('q', '')
    category = request.args.get('category', '')
    item_type = request.args.get('type', 'all')
    lost_items, found_items = [], []
    if query or category:
        conn = get_db()
        base_filter = "WHERE (item_name LIKE ? OR description LIKE ?)"
        params = [f'%{query}%', f'%{query}%']
        if category:
            base_filter += " AND category = ?"
            params.append(category)
        if item_type in ('lost', 'all'):
            lost_items = conn.execute(
                f"SELECT l.*, u.username FROM lost_items l JOIN users u ON l.user_id=u.id {base_filter} ORDER BY l.created_at DESC",
                params
            ).fetchall()
        if item_type in ('found', 'all'):
            found_items = conn.execute(
                f"SELECT f.*, u.username FROM found_items f JOIN users u ON f.user_id=u.id {base_filter} ORDER BY f.created_at DESC",
                params
            ).fetchall()
        conn.close()
    return render_template('search.html', lost_items=lost_items, found_items=found_items, query=query, category=category, item_type=item_type)

@app.route('/claim/<int:found_id>', methods=['GET', 'POST'])
@login_required
def claim(found_id):
    conn = get_db()
    item = conn.execute('SELECT * FROM found_items WHERE id = ?', (found_id,)).fetchone()
    if not item:
        flash('Item not found.', 'error')
        return redirect(url_for('search'))
    if request.method == 'POST':
        message = request.form['message']
        existing = conn.execute(
            'SELECT * FROM claims WHERE claimant_id=? AND found_item_id=?',
            (current_user.id, found_id)
        ).fetchone()
        if existing:
            flash('You have already submitted a claim for this item.', 'error')
        else:
            conn.execute(
                'INSERT INTO claims (claimant_id, found_item_id, message) VALUES (?,?,?)',
                (current_user.id, found_id, message)
            )
            conn.commit()
            flash('Claim submitted! The finder will be notified.', 'success')
            conn.close()
            return redirect(url_for('dashboard'))
    conn.close()
    return render_template('claim.html', item=item)

@app.route('/my_items')
@login_required
def my_items():
    conn = get_db()
    lost = conn.execute('SELECT * FROM lost_items WHERE user_id=? ORDER BY created_at DESC', (current_user.id,)).fetchall()
    found = conn.execute('SELECT * FROM found_items WHERE user_id=? ORDER BY created_at DESC', (current_user.id,)).fetchall()
    claims = conn.execute(
        'SELECT c.*, f.item_name FROM claims c JOIN found_items f ON c.found_item_id=f.id WHERE c.claimant_id=? ORDER BY c.created_at DESC',
        (current_user.id,)
    ).fetchall()
    conn.close()
    return render_template('my_items.html', lost=lost, found=found, claims=claims)

if __name__ == '__main__':
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    init_db()
    app.run(debug=True)