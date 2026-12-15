"""Unit and SQLite tests. No Flask server is required."""
import csv
import io
import sqlite3
from contextlib import closing
from decimal import Decimal

import pytest
from create_db import create_database, connect_db
from inventory import (CSV_FIELDS, dashboard_data, export_csv, insert_product,
                       parse_csv, reorder_quantity, stock_status, validate_product)


def product_data(**changes):
    data = dict(sku='TEST100', name='Test Stapler', category='Accessories',
                quantity='5', price='9.99', status='active', description='Sample',
                reorder_point='10', target_stock='30')
    data.update(changes)
    return data


def csv_text(*rows):
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def test_valid_product():
    p = validate_product(product_data(sku=' test100 ', name=' Test Stapler '))
    assert p['sku'] == 'TEST100'
    assert p['name'] == 'Test Stapler'
    assert p['quantity'] == 5
    assert p['price'] == 9.99


@pytest.mark.parametrize('changes', [
    {'sku': ''}, {'sku': 'BAD/ID'}, {'name': ' '}, {'category': ''},
    {'quantity': '-1'}, {'quantity': '1.5'}, {'quantity': '1000001'},
    {'price': '-1'}, {'price': 'NaN'}, {'price': 'Infinity'}, {'price': '1.001'},
    {'status': 'unknown'}, {'reorder_point': '-1'}, {'target_stock': '10'},
    {'description': 'x' * 501},
])
def test_invalid_product(changes):
    with pytest.raises(ValueError):
        validate_product(product_data(**changes))


@pytest.mark.parametrize('quantity,status,expected,reorder', [
    ('11', 'active', 'In stock', 0), ('10', 'active', 'Low stock', 20),
    ('5', 'active', 'Low stock', 25), ('0', 'active', 'Out of stock', 30),
    ('0', 'inactive', 'Inactive', 0),
])
def test_stock_rules(quantity, status, expected, reorder):
    p = validate_product(product_data(quantity=quantity, status=status))
    assert stock_status(p) == expected
    assert reorder_quantity(p) == reorder


def test_dashboard(tmp_path):
    path = tmp_path / 'test.db'
    create_database(path)
    with closing(connect_db(path)) as db:
        stats = dashboard_data(db.execute('SELECT * FROM products').fetchall())
    assert stats['total_products'] == 5
    assert stats['active_products'] == 5
    assert stats['total_units'] == 160
    assert stats['inventory_value'] == Decimal('1078.40')
    assert stats['low_stock'] == 1
    assert stats['out_of_stock'] == 1
    assert stats['reorder_units'] == 65
    assert stats['categories'] == [('Stationery', 125), ('Paper Products', 30), ('Accessories', 5)]


def test_empty_dashboard():
    stats = dashboard_data([])
    assert stats['total_products'] == 0
    assert stats['inventory_value'] == 0
    assert stats['category_max'] == 1
    assert stats['alerts'] == []


def test_inactive_not_in_active_kpis():
    p = validate_product(product_data(status='inactive'))
    stats = dashboard_data([p])
    assert stats['total_products'] == 1
    assert stats['active_products'] == 0
    assert stats['total_units'] == 0
    assert stats['statuses']['Inactive'] == 1
    assert stats['reorder_units'] == 0


def test_csv_valid():
    rows = parse_csv(csv_text(product_data(), product_data(sku='TEST101')))
    assert len(rows) == 2
    assert rows[1]['sku'] == 'TEST101'


def test_csv_duplicate():
    with pytest.raises(ValueError, match='Duplicate SKU'):
        parse_csv(csv_text(product_data(), product_data(sku='test100')))


def test_csv_bad_header():
    with pytest.raises(ValueError, match='headers'):
        parse_csv('sku,name\nTEST,Test\n')


def test_csv_bad_row():
    with pytest.raises(ValueError, match='CSV line 3'):
        parse_csv(csv_text(product_data(), product_data(sku='TEST101', quantity='-1')))


def test_csv_empty():
    with pytest.raises(ValueError, match='no products'):
        parse_csv(csv_text())


def test_csv_wrong_column_count():
    with pytest.raises(ValueError, match='wrong number of columns'):
        parse_csv(','.join(CSV_FIELDS) + '\nTEST,Name\n')


def test_csv_formula_safety():
    p = validate_product(product_data(description='=1+1'))
    row = next(csv.DictReader(io.StringIO(export_csv([p]))))
    assert row['description'] == "'=1+1"
    assert row['price'] == '9.99'


def test_export_import_roundtrip():
    p = validate_product(product_data(description='Notes, with a comma\nand a new line'))
    assert parse_csv(export_csv([p])) == [p]


def test_migration_preserves_old_records(tmp_path):
    path = tmp_path / 'legacy.db'
    # Exact original product and submissions schema (before V2).
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('''CREATE TABLE products (sku TEXT PRIMARY KEY, name TEXT NOT NULL,
            category TEXT NOT NULL, quantity INTEGER NOT NULL, price REAL NOT NULL,
            status TEXT NOT NULL, description TEXT)''')
        db.execute('''CREATE TABLE submissions (id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL,
            quantity INTEGER NOT NULL, price REAL NOT NULL, status TEXT NOT NULL,
            description TEXT, submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        data = ('ST007', 'Pastel Highlighters', 'Stationery', 25, 7.99, 'active', 'Original data')
        db.execute('INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?)', data)
        db.execute('''INSERT INTO submissions (sku, name, category, quantity, price, status, description)
            VALUES (?, ?, ?, ?, ?, ?, ?)''', data)
    create_database(path)
    create_database(path)  # Migration can be run repeatedly.
    with closing(connect_db(path)) as db:
        rows = db.execute('SELECT * FROM products').fetchall()
        assert len(rows) == 1
        assert rows[0]['sku'] == 'ST007'
        assert rows[0]['quantity'] == 25
        assert rows[0]['reorder_point'] == 10
        assert rows[0]['target_stock'] == 50
        assert db.execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 1


def test_deleted_seed_not_restored(tmp_path):
    path = tmp_path / 'test.db'
    create_database(path)
    with closing(connect_db(path)) as db, db:
        db.execute("DELETE FROM products WHERE sku='ST001'")
    create_database(path)
    with closing(connect_db(path)) as db:
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 4


def test_atomic_import_rollback(tmp_path):
    path = tmp_path / 'test.db'
    create_database(path)
    with pytest.raises(ValueError, match='already exists'):
        with closing(connect_db(path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            insert_product(db, validate_product(product_data()))
            insert_product(db, validate_product(product_data(sku='ST001')))
    with closing(connect_db(path)) as db:
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 5
        assert db.execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 0
