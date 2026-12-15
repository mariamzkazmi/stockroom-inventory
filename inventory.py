"""Inventory business rules, independent of Flask."""
import csv
import io
import re
from decimal import Decimal, InvalidOperation

CSV_FIELDS = ['sku', 'name', 'category', 'quantity', 'price', 'status',
              'description', 'reorder_point', 'target_stock']
MAX_IMPORT_ROWS = 1000
MAX_QUANTITY = 1_000_000


def validate_product(data):
    """Convert form/CSV strings into validated product values."""
    product = {}
    for field in ['sku', 'name', 'category', 'description', 'status']:
        product[field] = str(data.get(field) or '').strip()
    product['sku'] = product['sku'].upper()
    product['status'] = product['status'].lower()

    if not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,29}', product['sku']):
        raise ValueError('SKU must be 1–30 letters, numbers, underscores or hyphens, starting with a letter or number.')
    if not 1 <= len(product['name']) <= 100:
        raise ValueError('Product name must contain 1–100 characters.')
    if not 1 <= len(product['category']) <= 60:
        raise ValueError('Category must contain 1–60 characters.')
    if len(product['description']) > 500:
        raise ValueError('Description must be 500 characters or fewer.')
    if product['status'] not in ('active', 'inactive'):
        raise ValueError('Status must be active or inactive.')
    for field in ['name', 'category', 'description']:
        if '\x00' in product[field]:
            raise ValueError('Text cannot contain null characters.')

    for field in ['quantity', 'reorder_point', 'target_stock']:
        label = field.replace('_', ' ').capitalize()
        try:
            number = int(str(data.get(field, '')).strip())
        except ValueError:
            raise ValueError(f'{label} must be a whole number.') from None
        if not 0 <= number <= MAX_QUANTITY:
            raise ValueError(f'{label} must be between 0 and {MAX_QUANTITY:,}.')
        product[field] = number
    if product['target_stock'] <= product['reorder_point']:
        raise ValueError('Target stock must be greater than the reorder point.')

    try:
        price = Decimal(str(data.get('price', '')).strip())
        if not price.is_finite() or not 0 <= price <= 1_000_000:
            raise ValueError
        if price != price.quantize(Decimal('0.01')):
            raise ValueError
    except (InvalidOperation, ValueError):
        raise ValueError('Price must be between $0 and $1,000,000 with at most two decimal places.') from None
    product['price'] = float(price)  # Retain compatibility with the original REAL column.
    return product


def stock_status(product):
    if product['status'] == 'inactive':
        return 'Inactive'
    if product['quantity'] == 0:
        return 'Out of stock'
    if product['quantity'] <= product['reorder_point']:
        return 'Low stock'
    return 'In stock'


def reorder_quantity(product):
    if stock_status(product) in ('Low stock', 'Out of stock'):
        return max(0, product['target_stock'] - product['quantity'])
    return 0


def dashboard_data(products):
    """Compute live KPIs and chart data from the current database rows."""
    active = [p for p in products if p['status'] == 'active']
    categories = {}
    statuses = {'In stock': 0, 'Low stock': 0, 'Out of stock': 0, 'Inactive': 0}
    alerts = []
    value = Decimal('0')
    for p in products:
        status = stock_status(p)
        statuses[status] += 1
        if p['status'] == 'active':
            categories[p['category']] = categories.get(p['category'], 0) + p['quantity']
            value += Decimal(str(p['price'])) * p['quantity']
        if status in ('Low stock', 'Out of stock'):
            alerts.append({**dict(p), 'stock_status': status,
                           'recommended': reorder_quantity(p)})
    alerts.sort(key=lambda p: (p['quantity'] != 0, p['quantity'], p['sku']))
    return {
        'total_products': len(products),
        'active_products': len(active),
        'total_units': sum(p['quantity'] for p in active),
        'inventory_value': value.quantize(Decimal('0.01')),
        'low_stock': statuses['Low stock'],
        'out_of_stock': statuses['Out of stock'],
        'alerts': alerts,
        'reorder_units': sum(p['recommended'] for p in alerts),
        'categories': sorted(categories.items(), key=lambda item: (-item[1], item[0])),
        'category_max': max([1] + list(categories.values())),
        'statuses': statuses,
        'status_max': max(1, len(products)),
    }


def insert_product(db, product):
    """Insert a product and keep an original-style creation record."""
    # Call inside a transaction. Named parameters use the validated dictionary.
    if db.execute('SELECT 1 FROM products WHERE sku = ? COLLATE NOCASE',
                  (product['sku'],)).fetchone():
        raise ValueError(f"SKU {product['sku']} already exists.")
    db.execute('''
        INSERT INTO products (sku, name, category, quantity, price, status,
            description, reorder_point, target_stock)
        VALUES (:sku, :name, :category, :quantity, :price, :status,
            :description, :reorder_point, :target_stock)
    ''', product)
    db.execute('''
        INSERT INTO submissions (sku, name, category, quantity, price, status, description)
        VALUES (:sku, :name, :category, :quantity, :price, :status, :description)
    ''', product)


def parse_csv(text):
    """Validate the entire import before the database is modified."""
    reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
    fields = reader.fieldnames or []
    if len(fields) != len(CSV_FIELDS) or set(fields) != set(CSV_FIELDS):
        raise ValueError('CSV headers must match the sample CSV exactly (order may differ).')
    products = []
    seen = set()
    for row in reader:
        if len(products) >= MAX_IMPORT_ROWS:
            raise ValueError(f'Import limit is {MAX_IMPORT_ROWS:,} products.')
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f'CSV line {reader.line_num}: wrong number of columns.')
        try:
            product = validate_product(row)
            if product['sku'] in seen:
                raise ValueError(f"Duplicate SKU {product['sku']} in CSV.")
        except ValueError as error:
            raise ValueError(f'CSV line {reader.line_num}: {error}') from None
        seen.add(product['sku'])
        products.append(product)
    if not products:
        raise ValueError('CSV contains no products.')
    return products


def safe_csv_text(value):
    """Reduce spreadsheet formula-injection risk when exporting untrusted text."""
    text = '' if value is None else str(value)
    if text.startswith(('\t', '\r', '\n')) or text.lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')):
        return "'" + text
    return text


def export_csv(products):
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for product in products:
        row = {field: product[field] for field in CSV_FIELDS}
        for field in ['sku', 'name', 'category', 'status', 'description']:
            row[field] = safe_csv_text(row[field])
        row['price'] = f"{row['price']:.2f}"
        writer.writerow(row)
    return output.getvalue()
