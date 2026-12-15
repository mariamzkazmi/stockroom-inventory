"""Create a fresh database or upgrade the original classroom database."""
import os
import sqlite3
from pathlib import Path
from contextlib import closing
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')
DB_PATH = BASE_DIR / os.getenv('DATABASE_PATH', 'inventory.db')

# Keep the original five example products. All data is fictional.
SAMPLE_PRODUCTS = [
    ('ST001', 'Spiral Notebook', 'Stationery', 45, 4.99, 'active', 'College ruled notebook', 10, 50),
    ('ST002', 'Ballpoint Pens', 'Stationery', 80, 6.49, 'active', 'Pack of black ink pens', 15, 100),
    ('ST003', 'Desk Organizer', 'Accessories', 5, 12.99, 'active', 'Desktop storage organizer', 10, 30),
    ('ST004', 'Printer Paper', 'Paper Products', 30, 8.99, 'active', 'White printer paper', 10, 50),
    ('ST005', 'File Folders', 'Accessories', 0, 5.99, 'active', 'Folders for organizing documents', 10, 40),
]


def connect_db(db_path=DB_PATH):
    connection = sqlite3.connect(db_path, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def create_database(db_path=DB_PATH):
    """Seed once; never restore deleted products or overwrite existing ones."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with closing(connect_db(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        existed = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='products'"
        ).fetchone()
        db.execute('''
            CREATE TABLE IF NOT EXISTS products (
                sku TEXT PRIMARY KEY NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity >= 0),
                price REAL NOT NULL CHECK (price >= 0),
                status TEXT NOT NULL CHECK (status IN ('active', 'inactive')),
                description TEXT,
                reorder_point INTEGER NOT NULL DEFAULT 10 CHECK (reorder_point >= 0),
                target_stock INTEGER NOT NULL DEFAULT 50 CHECK (target_stock > reorder_point)
            )
        ''')
        # ALTER TABLE adds only the missing fields to the original schema.
        columns = [row['name'] for row in db.execute('PRAGMA table_info(products)')]
        if 'reorder_point' not in columns:
            db.execute('ALTER TABLE products ADD COLUMN reorder_point INTEGER NOT NULL DEFAULT 10')
        if 'target_stock' not in columns:
            db.execute('ALTER TABLE products ADD COLUMN target_stock INTEGER NOT NULL DEFAULT 50')

        # Preserve the original history of product creation submissions.
        db.execute('''
            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                status TEXT NOT NULL,
                description TEXT,
                submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        if not existed:
            db.executemany('''
                INSERT INTO products (sku, name, category, quantity, price,
                    status, description, reorder_point, target_stock)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', SAMPLE_PRODUCTS)


if __name__ == '__main__':
    create_database()
    print(f'Database ready: {DB_PATH}')
