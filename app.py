"""Stockroom Inventory: Flask routes connect templates and business rules."""
import csv
import os
import secrets
import sqlite3
from contextlib import closing

from flask import (Flask, abort, flash, redirect, render_template,
                   request, Response, session, url_for)
from create_db import DB_PATH, connect_db, create_database
from inventory import (CSV_FIELDS, dashboard_data, export_csv, insert_product,
                       parse_csv, reorder_quantity, stock_status, validate_product)

app = Flask(__name__)
app.config.update(
    DATABASE=DB_PATH,
    ALLOW_WRITES=os.getenv('ALLOW_WRITES', '0') == '1',
    SECRET_KEY=os.getenv('SECRET_KEY') or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=1024 * 1024,  # 1 MiB, including upload form overhead
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.getenv('COOKIE_SECURE', '0') == '1',
)
if app.config['ALLOW_WRITES'] and len(os.getenv('SECRET_KEY', '')) < 32:
    raise RuntimeError('Set a random SECRET_KEY of at least 32 characters in .env before enabling writes.')


def get_db_connection():
    return connect_db(app.config['DATABASE'])


def all_products():
    with closing(get_db_connection()) as db:
        return db.execute('SELECT * FROM products ORDER BY name COLLATE NOCASE, sku').fetchall()


def get_product(sku):
    with closing(get_db_connection()) as db:
        item = db.execute('SELECT * FROM products WHERE sku = ?', (sku,)).fetchone()
    if item is None:
        abort(404)
    return item


# A token links POST forms to the browser session (CSRF protection).
@app.context_processor
def template_helpers():
    if app.config['ALLOW_WRITES'] and 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return dict(can_edit=app.config['ALLOW_WRITES'],
                csrf_token=session.get('csrf_token', ''),
                stock_status=stock_status, reorder_quantity=reorder_quantity)


@app.before_request
def protect_write_routes():
    if request.method == 'POST':
        if not app.config['ALLOW_WRITES']:
            abort(403, description='The public demo is read-only.')
        token = session.get('csrf_token', '')
        submitted = request.form.get('csrf_token', '')
        if not token or not submitted.isascii() or not secrets.compare_digest(token, submitted):
            abort(400, description='Invalid or expired form token. Reload the page and try again.')


@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if request.method == 'POST' or app.config['ALLOW_WRITES']:
        response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/')
def home():
    return render_template('index.html')


@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html', stats=dashboard_data(all_products()))


@app.route('/search')
@app.route('/products')
def products():
    keyword = request.args.get('search', '').strip()[:100]
    stock = request.args.get('stock', 'all')
    if stock not in ('all', 'low', 'out', 'inactive'):
        stock = 'all'
    with closing(get_db_connection()) as db:
        # instr() treats percent signs and underscores as literal text.
        items = db.execute('''
            SELECT * FROM products
            WHERE instr(lower(sku), lower(?)) > 0
               OR instr(lower(name), lower(?)) > 0
               OR instr(lower(category), lower(?)) > 0
               OR instr(lower(coalesce(description, '')), lower(?)) > 0
            ORDER BY name COLLATE NOCASE, sku
        ''', (keyword, keyword, keyword, keyword)).fetchall()
    if stock == 'low':
        items = [p for p in items if stock_status(p) in ('Low stock', 'Out of stock')]
    elif stock == 'out':
        items = [p for p in items if stock_status(p) == 'Out of stock']
    elif stock == 'inactive':
        items = [p for p in items if stock_status(p) == 'Inactive']
    return render_template('products.html', items=items, keyword=keyword, stock=stock)


@app.route('/products/<sku>')
def product_detail(sku):
    return render_template('detail.html', item=get_product(sku))


@app.route('/form')
def form():
    if not app.config['ALLOW_WRITES']:
        abort(403, description='Product creation is disabled in the public demo.')
    item = dict(status='active', reorder_point=10, target_stock=50)
    return render_template('form.html', item=item, editing=False)


@app.route('/submit', methods=['POST'])
def submit():
    try:
        product = validate_product(request.form)
        with closing(get_db_connection()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            insert_product(db, product)
    except ValueError as error:
        return render_template('form.html', item=request.form, editing=False,
                               error=str(error)), 400
    flash('Product added successfully!', 'success')
    return redirect(url_for('product_detail', sku=product['sku']))


@app.route('/products/<sku>/edit', methods=['GET', 'POST'])
def edit_product(sku):
    if not app.config['ALLOW_WRITES']:
        abort(403, description='Editing is disabled in the public demo.')
    item = get_product(sku)
    if request.method == 'POST':
        values = request.form.to_dict()
        values['sku'] = sku  # SKU is an immutable identifier.
        try:
            product = validate_product(values)
        except ValueError as error:
            return render_template('form.html', item=values, editing=True,
                                   error=str(error)), 400
        product['original_sku'] = sku
        with closing(get_db_connection()) as db, db:
            result = db.execute('''
                UPDATE products SET name=:name, category=:category, quantity=:quantity,
                    price=:price, status=:status, description=:description,
                    reorder_point=:reorder_point, target_stock=:target_stock
                WHERE sku=:original_sku
            ''', product)
            if result.rowcount == 0:
                abort(404)
        flash('Product updated successfully!', 'success')
        return redirect(url_for('product_detail', sku=sku))
    return render_template('form.html', item=dict(item), editing=True)


@app.route('/products/<sku>/delete', methods=['GET', 'POST'])
def delete_product(sku):
    if not app.config['ALLOW_WRITES']:
        abort(403, description='Deletion is disabled in the public demo.')
    item = get_product(sku)
    if request.method == 'POST':
        with closing(get_db_connection()) as db, db:
            result = db.execute('DELETE FROM products WHERE sku = ?', (sku,))
            if result.rowcount == 0:
                abort(404)
        flash('Product deleted successfully!', 'success')
        return redirect(url_for('products'))
    return render_template('delete.html', item=item)


@app.route('/import', methods=['GET', 'POST'])
def import_products():
    if not app.config['ALLOW_WRITES']:
        abort(403, description='CSV import is disabled in the public demo.')
    if request.method == 'POST':
        file = request.files.get('file')
        try:
            if not file or not file.filename.lower().endswith('.csv'):
                raise ValueError('Choose a CSV file.')
            text = file.read().decode('utf-8-sig')
            products_to_add = parse_csv(text)
            # All rows succeed, or the transaction rolls back all rows.
            with closing(get_db_connection()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                for product in products_to_add:
                    insert_product(db, product)
        except UnicodeDecodeError:
            return render_template('import.html', fields=CSV_FIELDS,
                                   error='Save your CSV with UTF-8 encoding.'), 400
        except (ValueError, csv.Error) as error:
            return render_template('import.html', fields=CSV_FIELDS,
                                   error=str(error)), 400
        flash(f'Imported {len(products_to_add)} product(s).', 'success')
        return redirect(url_for('products'))
    return render_template('import.html', fields=CSV_FIELDS)


@app.route('/export')
def export_products():
    return Response('\ufeff' + export_csv(all_products()),
                    content_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="inventory.csv"'})


@app.route('/contact')
def contact():
    return render_template('contact.html')


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def http_error(error):
    messages = {404: 'That page or product could not be found.',
                413: 'The request is too large. Upload a CSV smaller than 1 MiB.',
                500: 'Something went wrong. Please try again later.'}
    message = messages.get(error.code, error.description)
    return render_template('error.html', code=error.code, message=message), error.code


@app.errorhandler(sqlite3.Error)
def database_error(error):
    app.logger.exception('Database operation failed')
    return render_template('error.html', code=500,
                           message='The database is unavailable. Please try again later.'), 500


if __name__ == '__main__':
    create_database(app.config['DATABASE'])
    # Loopback only; use Gunicorn for deployment, never Flask debug mode.
    app.run(host='127.0.0.1', port=5001, debug=False)
