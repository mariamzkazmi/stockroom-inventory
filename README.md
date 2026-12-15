# Stockroom Inventory

**Inventory management and analytics platform for small businesses**

## Project overview

Stockroom Inventory is a full-stack web application designed to centralize product information, monitor stock levels, and support replenishment decisions for a fictional small office supply retailer. It combines inventory management with operational analytics in a single, browser-based interface.

Small businesses that rely on spreadsheets or manual recordkeeping can face inconsistent inventory records, limited visibility into stock shortages, and inefficient replenishment processes. Stockroom addresses these challenges by providing a searchable inventory database, standardized product management workflows, and a dashboard that translates current stock data into actionable recommendations.

The application is an independent portfolio project built with fictional business data. Its objective is to demonstrate how software development, database management, and business analytics can be combined to address an operational problem.


![Stockroom inventory dashboard showing operational KPIs and replenishment alerts](docs/screenshots/dashboard.png)


## Core features

| Capability | Description |
|---|---|
| Inventory management | Full create, read, update, and delete (CRUD) operations, including individual product details and deletion confirmation. |
| Search and filtering | Keyword search across product names, SKUs, categories, and descriptions, with stock-status filters. |
| Analytics dashboard | Six dynamically calculated KPIs, category-level inventory visualization, and stock-status distribution. |
| Replenishment planning | Product-specific reorder points, target stock levels, and automatic on-page low-stock and out-of-stock alerts. |
| CSV data exchange | Validated bulk product imports and complete inventory exports, with duplicate detection and transactional rollback. |
| Data integrity | Server-side validation, unique product identifiers, parameterized SQL, and user-friendly error handling. |
| Automated testing | 63 unit, database, and Flask integration test cases, with continuous integration configured through GitHub Actions. |

### Inventory management

Product records include a unique stock keeping unit (SKU), name, category, quantity, unit price, activity status, description, and replenishment parameters. Existing records can be updated without changing their SKU. Products can be searched, filtered, viewed individually, or removed after confirmation.


![Searchable inventory table with stock status and product management actions](docs/screenshots/inventory.png)



![Product editing form with inventory and replenishment parameters](docs/screenshots/edit-product.png)

### Bulk data processing

CSV imports support up to 1,000 products per operation, subject to a 1 MiB HTTP request limit. Every row is validated before insertion; duplicate identifiers or invalid records cause the entire import to fail rather than leaving partial changes. Imports create new products only and do not overwrite existing records.

The export feature generates a CSV containing the complete inventory, regardless of the current search filter. Exported text is escaped where necessary to reduce spreadsheet formula-injection risk.


![Successful bulk CSV import of sample inventory products](docs/screenshots/csv-import.png)


## Technology stack

| Layer | Technology | Responsibility |
|---|---|---|
| Application | Python, Flask | HTTP routing, request processing, and application logic |
| Presentation | HTML, Jinja, CSS | Server-rendered templates, forms, responsive layout, and charts |
| Database | SQLite, Python `sqlite3` | Persistent product records and creation history |
| Data processing | Python `csv`, `decimal` | CSV serialization, validation, and inventory value calculations |
| Testing | pytest | Unit, database, and web application integration tests |
| Configuration | python-dotenv | Environment-based configuration |
| Continuous integration | GitHub Actions | Automated test execution on pushes and pull requests |
| Application server | Gunicorn | Production-serving capability for Flask |

The interface uses a shared base template and a consistent stylesheet. Dashboard visualizations are rendered with HTML and CSS, avoiding dependencies on external charting services or JavaScript frameworks.

## Application architecture

Stockroom follows a three-layer, server-rendered architecture that separates presentation, application logic, and data storage. The separation makes business rules independently testable and keeps database management distinct from HTTP request handling.

```mermaid
flowchart TD
    U[User browser]
    subgraph P[Presentation layer]
        T[Jinja HTML templates]
        S[CSS and static assets]
    end
    subgraph A[Application layer]
        F[Flask routes — app.py]
        L[Business logic — inventory.py]
    end
    subgraph D[Data layer]
        C[Database access and schema — create_db.py]
        DB[(SQLite inventory.db)]
    end
    U -->|HTTP requests| F
    F -->|Validation, calculations, CSV processing| L
    L -->|Results| F
    F -->|Queries and transactions| C
    C <-->|SQL| DB
    F -->|Template context| T
    T -->|Rendered HTML| U
    S -->|Styling and media| U
```

- **Presentation layer:** Jinja templates render database records, dashboard metrics, search results, and forms. Shared CSS maintains a consistent interface across pages.
- **Application layer:** `app.py` coordinates routing, request handling, database operations, and responses. `inventory.py` contains reusable validation, stock classification, reorder calculations, dashboard aggregation, and CSV utilities.
- **Data layer:** `create_db.py` establishes SQLite connections, initializes the schema, migrates legacy product records, and seeds fictional sample inventory on first creation.

**Example request flow:** A product creation form sends a POST request to Flask. The application checks the form token, validates the submitted values, and inserts the product and its creation-history record within a single database transaction. It then redirects to the product detail page. The next dashboard request recalculates KPIs from the updated inventory.

## Project structure

```text
stockroom-inventory/
├── app.py                      # Flask routes and request handling
├── inventory.py                # Business logic and CSV utilities
├── create_db.py                # Database schema, connections and migration
├── test_inventory.py           # Business logic and database tests
├── test_script.py              # Flask integration tests
├── requirements.txt           # Runtime dependencies
├── requirements-dev.txt       # Development and test dependencies
├── .env.example               # Environment configuration template
├── .gitignore                 # Local file exclusions
├── .github/
│   └── workflows/
│       └── tests.yml           # Continuous integration workflow
├── templates/
│   ├── base.html              # Shared page layout
│   ├── index.html             # Home
│   ├── dashboard.html         # KPIs, charts and stock alerts
│   ├── products.html          # Inventory search and listing
│   ├── detail.html            # Individual product details
│   ├── form.html              # Create and edit product forms
│   ├── delete.html            # Deletion confirmation
│   ├── import.html            # CSV upload
│   ├── contact.html           # Project information
│   └── error.html             # Error responses
├── static/
│   ├── style.css              # Shared styling and visualizations
│   ├── sample_import.csv      # Fictional sample import data
│   └── images/                # Application illustrations
└── README.md
```

The SQLite database and local environment configuration are generated separately from the source repository.

## Database schema

The application uses two SQLite tables. `products` represents the current inventory, while `submissions` preserves historical records of successful product additions through the form or CSV import.

### `products` — Current inventory

| Field | Type | Description |
|---|---|---|
| `sku` | TEXT · Primary key | Unique, immutable product identifier |
| `name` | TEXT | Product name |
| `category` | TEXT | Product classification |
| `quantity` | INTEGER | Current units on hand |
| `price` | REAL | Unit price in USD |
| `status` | TEXT | Active or inactive |
| `description` | TEXT | Optional product notes |
| `reorder_point` | INTEGER | Quantity at which replenishment is triggered |
| `target_stock` | INTEGER | Desired quantity after replenishment |

### `submissions` — Product creation history

| Field | Type | Description |
|---|---|---|
| `id` | INTEGER · Primary key | Auto-incrementing creation record identifier |
| `sku` | TEXT | SKU at the time of creation |
| `name` | TEXT | Submitted product name |
| `category` | TEXT | Submitted category |
| `quantity` | INTEGER | Initial quantity |
| `price` | REAL | Initial unit price |
| `status` | TEXT | Initial activity status |
| `description` | TEXT | Submitted product description |
| `submitted_at` | TIMESTAMP | Creation timestamp |

Creation records are retained when a product is edited or deleted. Because a deleted SKU can be reused, historical records have their own primary key and no foreign key to the current product table. The history is not a comprehensive audit log of stock movements, updates, or deletions, and it does not store reorder parameters.

The database initializer adds missing replenishment fields to the original inventory schema without overwriting existing products. Seed records are inserted only when the products table is first created.

## Flask routes

| HTTP method | Route | Purpose |
|---|---|---|
| GET | `/` | Home page and application overview |
| GET | `/dashboard` | Inventory KPIs, charts, and replenishment alerts |
| GET | `/products` | Inventory listing, keyword search, and stock filters |
| GET | `/search` | Alias for inventory search |
| GET | `/products/<sku>` | Individual product details |
| GET | `/form` | New product form |
| POST | `/submit` | Create a product and record its creation |
| GET / POST | `/products/<sku>/edit` | Display edit form or save changes |
| GET / POST | `/products/<sku>/delete` | Confirm or execute deletion |
| GET / POST | `/import` | Display CSV upload form or process import |
| GET | `/export` | Download the complete inventory as CSV |
| GET | `/contact` | Project information |

All operations that modify records use POST requests. Search and stock filters are passed as query parameters, such as `/products?search=notebook&stock=all`.

## Inventory analytics and planning logic

### Dashboard KPIs

The dashboard calculates its metrics from current SQLite records on every page request.

| KPI | Definition |
|---|---|
| Total SKUs | Count of all product records, including inactive items |
| Active units | Sum of quantities for active products |
| Active stock value | Sum of quantity × unit price for active products |
| Low-stock products | Count of active products with positive stock at or below their reorder point |
| Out-of-stock products | Count of active products with zero units on hand |
| Suggested reorder units | Sum of recommended replenishment quantities across all active stock alerts |

Category visualizations show units on hand for active products. Stock-status charts show the distribution of product records across in-stock, low-stock, out-of-stock, and inactive categories.

Stock value represents inventory at the recorded unit price, not necessarily its acquisition cost or accounting valuation. Monetary aggregation uses Python `Decimal`, while the stored price retains the original SQLite `REAL` format.

### Stock classification

| Condition | Stock classification |
|---|---|
| Product is inactive | Inactive |
| Active product with zero quantity | Out of stock |
| Active product with positive quantity at or below the reorder point | Low stock |
| Active product with quantity above the reorder point | In stock |

### Replenishment recommendations

Each product has two configurable planning parameters:

- **Reorder point:** The stock threshold at which replenishment becomes necessary.
- **Target stock:** The desired quantity to restore inventory to after replenishment. It must exceed the reorder point.

For active products classified as low stock or out of stock, the recommended purchase quantity is calculated as:

```text
Recommended reorder quantity = max(0, target stock − current quantity)
```

For example, a desk organizer with five units available, a reorder point of ten, and a target stock of thirty triggers a recommendation to replenish twenty-five units.

Products with sufficient inventory or an inactive status receive no recommendation. Out-of-stock products are prioritized at the top of the dashboard alerts table.

This threshold-based approach provides straightforward, explainable replenishment recommendations. Alerts are calculated within the application when pages load; they are not scheduled notifications, automatic purchase orders, or demand forecasts.


![Product details showing a low-stock alert and calculated reorder quantity](docs/screenshots/reorder-recommendation.png)


## Application reliability

The application includes server-side field validation, case-insensitive duplicate SKU checks on creation, parameterized SQL queries, transactional rollback, CSRF protection for write requests, upload size limits, and custom HTTP and database error responses.

Write access is configurable. Full CRUD and CSV import are supported in a write-enabled environment; a read-only demonstration mode retains dashboard, search, product details, and CSV export while blocking mutations on the backend. The application does not currently implement user authentication or role-based access, and is not designed as a production multi-user inventory system.

### Automated testing

The project includes **63 automated test cases**, all of which passed during local verification on December 14, 2026.

| Test suite | Cases | Scope | Local result |
|---|---:|---|---|
| `test_inventory.py` | 35 | Validation, inventory calculations, database migration, CSV processing, and transaction behavior | 35 passed |
| `test_script.py` | 28 | Page rendering, CRUD, search, filtering, imports and exports, error handling, and request protections | 28 passed |
| **Total** | **63** | **Unit, database, and integration testing** | **63 passed** |

The tests use temporary SQLite databases, isolating automated verification from the application's inventory records. A GitHub Actions workflow is configured to execute the same suite on Python 3.12 when changes are pushed or pull requests are opened.


![Pytest verification showing all 63 automated tests passing](docs/screenshots/test-results.png)
