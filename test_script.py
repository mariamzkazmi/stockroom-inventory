"""Flask integration tests: simulate browser requests against temporary SQLite."""
import csv
import io
from contextlib import closing

import pytest
from app import app
from create_db import create_database, connect_db
from test_inventory import product_data, csv_text


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / 'test.db'
    create_database(path)
    monkeypatch.setitem(app.config, 'DATABASE', path)
    monkeypatch.setitem(app.config, 'TESTING', True)
    monkeypatch.setitem(app.config, 'SECRET_KEY', 'testing-only-not-a-real-secret')
    monkeypatch.setitem(app.config, 'ALLOW_WRITES', True)
    monkeypatch.setitem(app.config, 'SESSION_COOKIE_SECURE', False)
    with app.test_client() as client:
        # Generate a real session form token as a browser would.
        assert client.get('/form').status_code == 200
        yield client


def token(client):
    with client.session_transaction() as session:
        return session['csrf_token']


def post_product(client, **changes):
    return client.post('/submit', data={**product_data(**changes),
                                         'csrf_token': token(client)},
                       follow_redirects=True)


def post_csv(client, content, name='inventory.csv'):
    return client.post('/import', data={
        'csrf_token': token(client),
        'file': (io.BytesIO(content.encode('utf-8')), name),
    }, follow_redirects=True)


@pytest.mark.parametrize('path,expected', [
    ('/', b'Welcome to Stockroom Inventory'),
    ('/dashboard', b'Inventory dashboard'),
    ('/products', b'Spiral Notebook'),
    ('/form', b'Submit Product'),
    ('/contact', b'About Stockroom'),
    ('/products/ST001', b'Spiral Notebook'),
    ('/import', b'Import products'),
])
def test_pages(client, path, expected):
    response = client.get(path)
    assert response.status_code == 200
    assert expected in response.data


def test_search(client):
    response = client.get('/search?search=NOTEBOOK')
    assert response.status_code == 200
    assert b'Spiral Notebook' in response.data
    assert b'Printer Paper' not in response.data


def test_search_no_results(client):
    response = client.get('/products?search=nonexistent')
    assert b'No matching products found' in response.data


def test_search_parameterized(client):
    response = client.get('/products', query_string={'search': "' OR 1=1 --"})
    assert response.status_code == 200
    assert b'No matching products found' in response.data


def test_filter(client):
    response = client.get('/products?stock=low')
    assert b'Desk Organizer' in response.data
    assert b'File Folders' in response.data
    assert b'Spiral Notebook' not in response.data


def test_create(client):
    response = post_product(client)
    assert response.status_code == 200
    assert b'Product added successfully!' in response.data
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute("SELECT quantity FROM products WHERE sku='TEST100'").fetchone()[0] == 5
        assert db.execute("SELECT COUNT(*) FROM submissions WHERE sku='TEST100'").fetchone()[0] == 1


def test_create_duplicate(client):
    response = post_product(client, sku='st001')
    assert response.status_code == 400
    assert b'already exists' in response.data


def test_create_invalid(client):
    response = post_product(client, quantity='-1')
    assert response.status_code == 400
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 5


def test_update_and_recalculate(client):
    response = client.post('/products/ST003/edit', data={
        **product_data(sku='ATTEMPTED-SKU-CHANGE', name='Updated Organizer', quantity='30'),
        'csrf_token': token(client),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'Product updated successfully!' in response.data
    with closing(connect_db(app.config['DATABASE'])) as db:
        p = db.execute("SELECT * FROM products WHERE sku='ST003'").fetchone()
        assert p['name'] == 'Updated Organizer' and p['quantity'] == 30
        assert db.execute("SELECT 1 FROM products WHERE sku='ATTEMPTED-SKU-CHANGE'").fetchone() is None
    assert b'Updated Organizer' not in client.get('/products?stock=low').data


def test_edit_validation(client):
    response = client.post('/products/ST003/edit', data={
        **product_data(target_stock='2'), 'csrf_token': token(client)})
    assert response.status_code == 400
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute("SELECT quantity FROM products WHERE sku='ST003'").fetchone()[0] == 5


def test_delete_confirmation_and_post(client):
    assert b'Confirm Delete' in client.get('/products/ST001/delete').data
    assert client.get('/products/ST001').status_code == 200  # GET does not delete.
    response = client.post('/products/ST001/delete', data={
        'csrf_token': token(client)}, follow_redirects=True)
    assert response.status_code == 200
    assert b'Product deleted successfully!' in response.data
    assert client.get('/products/ST001').status_code == 404


def test_delete_keeps_creation_history(client):
    post_product(client)
    client.post('/products/TEST100/delete', data={'csrf_token': token(client)})
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute("SELECT COUNT(*) FROM submissions WHERE sku='TEST100'").fetchone()[0] == 1


def test_missing_product(client):
    assert client.get('/products/MISSING').status_code == 404
    assert client.get('/products/MISSING/edit').status_code == 404


def test_dashboard_alerts(client):
    response = client.get('/dashboard')
    assert b'$1,078.40' in response.data
    assert b'Desk Organizer' in response.data
    assert b'File Folders' in response.data


def test_import(client):
    response = post_csv(client, csv_text(product_data(), product_data(sku='TEST101')))
    assert response.status_code == 200
    assert b'Imported 2 product(s).' in response.data
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 7
        assert db.execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 2


def test_import_rollback(client):
    response = post_csv(client, csv_text(product_data(), product_data(sku='ST001')))
    assert response.status_code == 400
    with closing(connect_db(app.config['DATABASE'])) as db:
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 5
        assert db.execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 0


def test_bad_import(client):
    assert post_csv(client, 'sku,name\nTEST,Test\n').status_code == 400
    assert post_csv(client, csv_text(product_data()), 'inventory.txt').status_code == 400


def test_export(client):
    response = client.get('/export')
    assert response.status_code == 200
    assert response.mimetype == 'text/csv'
    assert 'attachment' in response.headers['Content-Disposition']
    rows = list(csv.DictReader(io.StringIO(response.data.decode('utf-8-sig'))))
    assert len(rows) == 5
    assert any(row['sku'] == 'ST001' and row['name'] == 'Spiral Notebook' for row in rows)


def test_missing_or_invalid_csrf(client):
    assert client.post('/submit', data=product_data()).status_code == 400
    assert client.post('/submit', data={**product_data(), 'csrf_token': 'wrong'}).status_code == 400
    assert client.post('/submit', data={**product_data(), 'csrf_token': 'é'}).status_code == 400


def test_read_only_mode(client, monkeypatch):
    monkeypatch.setitem(app.config, 'ALLOW_WRITES', False)
    assert client.get('/dashboard').status_code == 200
    assert b'Read-only mode' in client.get('/products').data
    assert client.get('/export').status_code == 200
    for path in ['/form', '/import', '/products/ST001/edit', '/products/ST001/delete']:
        assert client.get(path).status_code == 403
    for path in ['/submit', '/import', '/products/ST001/edit', '/products/ST001/delete']:
        assert client.post(path, data={'csrf_token': token(client)}).status_code == 403
    assert client.get('/products/ST001').status_code == 200


def test_upload_limit(client):
    response = post_csv(client, 'x' * (1024 * 1024 + 1))
    assert response.status_code == 413


def test_missing_database(client, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, 'DATABASE', tmp_path / 'missing.db')
    response = client.get('/products')
    assert response.status_code == 500
    assert b'The database is unavailable' in response.data
