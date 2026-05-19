import os
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, g, flash
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-key-change-me')
app.config['DATABASE'] = os.path.join(app.root_path, 'textswap.db')
app.config['UPLOAD_FOLDER'] = os.path.join(app.root_path, 'static', 'uploads')
app.config['ALLOWED_EXTENSIONS'] = {'png', 'jpg', 'jpeg', 'gif'}

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# ------- DB setup -------
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            campus TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            author TEXT DEFAULT '',
            isbn TEXT DEFAULT '',
            course_code TEXT DEFAULT '',
            condition TEXT NOT NULL,
            price REAL NOT NULL,
            description TEXT DEFAULT '',
            image_filename TEXT DEFAULT '',
            seller_id INTEGER NOT NULL,
            category_id INTEGER,
            status TEXT DEFAULT 'available',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (seller_id) REFERENCES users(id),
            FOREIGN KEY (category_id) REFERENCES categories(id)
        );
        CREATE TABLE IF NOT EXISTS interests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            message TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (item_id) REFERENCES items(id),
            FOREIGN KEY (user_id) REFERENCES users(id),
            UNIQUE(item_id, user_id)
        );
    ''')
    db.commit()
    # seed categories and demo data if empty
    if db.execute('SELECT COUNT(*) FROM categories').fetchone()[0] == 0:
        for cat in ['Computer Science', 'Mathematics', 'English', 'Biology', 'Physics', 'Chemistry', 'Economics', 'History', 'Arts', 'Other']:
            db.execute('INSERT INTO categories (name) VALUES (?)', (cat,))
    if db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
        demo_password = generate_password_hash('password123')
        db.execute('INSERT INTO users (username, password_hash, campus) VALUES (?, ?, ?)',
                   ('alex_cs', demo_password, 'State University'))
        db.execute('INSERT INTO users (username, password_hash, campus) VALUES (?, ?, ?)',
                   ('maria_eng', demo_password, 'City College'))
        db.execute('INSERT INTO users (username, password_hash, campus) VALUES (?, ?, ?)',
                   ('jordan_bio', demo_password, 'Tech Institute'))
        db.commit()
        # grab user ids
        alex = db.execute('SELECT id FROM users WHERE username=?', ('alex_cs',)).fetchone()[0]
        maria = db.execute('SELECT id FROM users WHERE username=?', ('maria_eng',)).fetchone()[0]
        jordan = db.execute('SELECT id FROM users WHERE username=?', ('jordan_bio',)).fetchone()[0]
        cs_id = db.execute('SELECT id FROM categories WHERE name=?', ('Computer Science',)).fetchone()[0]
        eng_id = db.execute('SELECT id FROM categories WHERE name=?', ('English',)).fetchone()[0]
        bio_id = db.execute('SELECT id FROM categories WHERE name=?', ('Biology',)).fetchone()[0]
        seed_items = [
            ('Intro to Algorithms', 'Thomas Cormen', '978-0262033848', 'CS201', 'Good', 25.0,
             'Used for one semester. Minimal highlights. Great condition.', 'algo.jpg', alex, cs_id),
            ('Calculus: Early Transcendentals', 'James Stewart', '978-1305272350', 'MATH101', 'Fair', 15.0,
             'Some wear on covers, all pages intact. Perfect for reference.', 'calc.jpg', alex, eng_id),
            ('Biology 2e', 'OpenStax', '978-1947172517', 'BIO101', 'Like New', 20.0,
             'Open textbook, but I printed and bound it. Practically new.', 'bio.jpg', jordan, bio_id),
            ('The Norton Anthology of English Literature', 'Stephen Greenblatt', '978-0393603125', 'ENG110', 'Acceptable', 30.0,
             'Slight water damage on bottom edge, but completely readable. Fits the course.', 'norton.jpg', maria, eng_id),
        ]
        db.executemany('''
            INSERT INTO items (title, author, isbn, course_code, condition, price, description, image_filename, seller_id, category_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', seed_items)
        db.commit()

def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']

# ------- Auth helpers -------
def login_required(view):
    from functools import wraps
    @wraps(view)
    def wrapped_view(**kwargs):
        if 'user_id' not in session:
            flash('Please log in first.')
            return redirect(url_for('login'))
        return view(**kwargs)
    return wrapped_view

# ------- Routes -------
@app.route('/')
def index():
    db = get_db()
    search = request.args.get('search', '')
    category_filter = request.args.get('category', '')
    sort = request.args.get('sort', 'newest')

    query = '''
        SELECT i.*, u.username AS seller_name, c.name AS category_name
        FROM items i
        JOIN users u ON i.seller_id = u.id
        LEFT JOIN categories c ON i.category_id = c.id
        WHERE i.status = 'available'
    '''
    params = []
    if search:
        query += ' AND (i.title LIKE ? OR i.author LIKE ? OR i.isbn LIKE ? OR i.course_code LIKE ?)'
        like = f'%{search}%'
        params.extend([like, like, like, like])
    if category_filter:
        query += ' AND c.name = ?'
        params.append(category_filter)

    if sort == 'price_low':
        query += ' ORDER BY i.price ASC'
    elif sort == 'price_high':
        query += ' ORDER BY i.price DESC'
    else:
        query += ' ORDER BY i.created_at DESC'

    items = db.execute(query, params).fetchall()
    categories = db.execute('SELECT name FROM categories ORDER BY name').fetchall()
    return render_template('index.html', items=items, categories=categories,
                           current_search=search, current_category=category_filter,
                           current_sort=sort)

@app.route('/items/<int:item_id>')
def item_detail(item_id):
    db = get_db()
    item = db.execute('''
        SELECT i.*, u.username AS seller_name, u.campus AS seller_campus, c.name AS category_name
        FROM items i
        JOIN users u ON i.seller_id = u.id
        LEFT JOIN categories c ON i.category_id = c.id
        WHERE i.id = ?
    ''', (item_id,)).fetchone()
    if item is None:
        flash('Item not found.')
        return redirect(url_for('index'))
    interest_count = db.execute('SELECT COUNT(*) FROM interests WHERE item_id = ?', (item_id,)).fetchone()[0]
    user_interested = False
    if 'user_id' in session:
        row = db.execute('SELECT id FROM interests WHERE item_id=? AND user_id=?',
                         (item_id, session['user_id'])).fetchone()
        user_interested = row is not None
    return render_template('item_detail.html', item=item, interest_count=interest_count,
                           user_interested=user_interested)

@app.route('/post', methods=['GET', 'POST'])
@login_required
def post_item():
    db = get_db()
    categories = db.execute('SELECT id, name FROM categories ORDER BY name').fetchall()
    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form.get('author', '').strip()
        isbn = request.form.get('isbn', '').strip()
        course_code = request.form.get('course_code', '').strip()
        condition = request.form['condition']
        price = request.form['price']
        description = request.form.get('description', '').strip()
        category_id = request.form.get('category_id')

        if not title or not condition or not price:
            flash('Title, condition, and price are required.')
            return render_template('post_item.html', categories=categories)
        try:
            price = float(price)
        except ValueError:
            flash('Price must be a number.')
            return render_template('post_item.html', categories=categories)

        image_filename = ''
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                # add timestamp to avoid collisions
                name, ext = os.path.splitext(filename)
                filename = f'{name}_{int(datetime.utcnow().timestamp())}{ext}'
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                image_filename = filename

        db.execute('''
            INSERT INTO items (title, author, isbn, course_code, condition, price, description, image_filename, seller_id, category_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (title, author, isbn, course_code, condition, price, description, image_filename,
              session['user_id'], category_id if category_id else None))
        db.commit()
        flash('Your textbook listing is live!')
        return redirect(url_for('index'))

    return render_template('post_item.html', categories=categories)

@app.route('/items/<int:item_id>/interest', methods=['POST'])
@login_required
def express_interest(item_id):
    db = get_db()
    item = db.execute('SELECT id, seller_id, status FROM items WHERE id=?', (item_id,)).fetchone()
    if not item:
        flash('Item not found.')
        return redirect(url_for('index'))
    if item['status'] != 'available':
        flash('This item is no longer available.')
        return redirect(url_for('item_detail', item_id=item_id))
    if item['seller_id'] == session['user_id']:
        flash('You cannot express interest in your own listing.')
        return redirect(url_for('item_detail', item_id=item_id))
    message = request.form.get('message', '').strip()[:200]
    try:
        db.execute('INSERT INTO interests (item_id, user_id, message) VALUES (?, ?, ?)',
                   (item_id, session['user_id'], message))
        db.commit()
        flash('You have expressed interest! The seller will be notified.')
    except sqlite3.IntegrityError:
        flash('You already expressed interest.')
    return redirect(url_for('item_detail', item_id=item_id))

@app.route('/items/<int:item_id>/sold', methods=['POST'])
@login_required
def mark_sold(item_id):
    db = get_db()
    item = db.execute('SELECT seller_id, status FROM items WHERE id=?', (item_id,)).fetchone()
    if not item:
        flash('Item not found.')
        return redirect(url_for('index'))
    if item['seller_id'] != session['user_id']:
        flash('Only the seller can mark an item as sold.')
        return redirect(url_for('item_detail', item_id=item_id))
    if item['status'] != 'available':
        flash('Item is already sold or rented.')
        return redirect(url_for('item_detail', item_id=item_id))
    db.execute('UPDATE items SET status = ? WHERE id = ?', ('rented', item_id))
    db.commit()
    flash('Marked as rented/sold.')
    return redirect(url_for('item_detail', item_id=item_id))

# ------- Auth routes -------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        db = get_db()
        user = db.execute('SELECT id, username, password_hash FROM users WHERE username = ?', (username,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Logged in successfully.')
            return redirect(url_for('index'))
        flash('Invalid username or password.')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        campus = request.form.get('campus', '').strip()
        if not username or not password:
            flash('Username and password required.')
            return render_template('register.html')
        db = get_db()
        existing = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            flash('Username already taken.')
            return render_template('register.html')
        db.execute('INSERT INTO users (username, password_hash, campus) VALUES (?, ?, ?)',
                   (username, generate_password_hash(password), campus))
        db.commit()
        flash('Account created! Please log in.')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.')
    return redirect(url_for('index'))

# ------- initialize -------
with app.app_context():
    init_db()

if __name__ == '__main__':
    app.run(debug=True)
# works
# good enough
