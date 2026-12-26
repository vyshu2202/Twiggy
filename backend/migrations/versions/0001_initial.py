"""Initial Twiggy schema."""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UP = [
    """CREATE TABLE restaurants (
	id VARCHAR(30) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	city VARCHAR(100) NOT NULL, 
	cuisine VARCHAR(100) NOT NULL, 
	description TEXT NOT NULL, 
	lat NUMERIC(9, 6) NOT NULL, 
	lng NUMERIC(9, 6) NOT NULL, 
	rating NUMERIC(3, 2) NOT NULL, 
	open_hours VARCHAR(50) NOT NULL, 
	is_open BOOLEAN NOT NULL, 
	price_band INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (rating BETWEEN 0 AND 5), 
	CHECK (price_band BETWEEN 1 AND 4), 
	CHECK (lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180)
)""",
    """CREATE INDEX ix_restaurants_city_cuisine ON restaurants (city, cuisine)""",
    """CREATE TABLE users (
	id SERIAL NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	password_hash TEXT NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (email)
)""",
    """CREATE TABLE addresses (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	address TEXT NOT NULL, 
	city VARCHAR(100) NOT NULL, 
	lat NUMERIC(9, 6), 
	lng NUMERIC(9, 6), 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)""",
    """CREATE INDEX ix_addresses_user_id ON addresses (user_id)""",
    """CREATE TABLE carts (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)""",
    """CREATE TABLE dishes (
	id VARCHAR(30) NOT NULL, 
	restaurant_id VARCHAR(30) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	veg_type VARCHAR(20) NOT NULL, 
	jain_friendly BOOLEAN NOT NULL, 
	spice_level INTEGER NOT NULL, 
	allergens JSONB NOT NULL, 
	price NUMERIC(12, 2) NOT NULL, 
	prep_minutes INTEGER NOT NULL, 
	rating NUMERIC(3, 2) NOT NULL, 
	available BOOLEAN, 
	PRIMARY KEY (id), 
	CHECK (veg_type IN ('veg','egg','nonveg')), 
	CHECK (spice_level BETWEEN 0 AND 5), 
	CHECK (price > 0 AND prep_minutes > 0 AND rating BETWEEN 0 AND 5), 
	FOREIGN KEY(restaurant_id) REFERENCES restaurants (id)
)""",
    """CREATE INDEX ix_dishes_restaurant_id ON dishes (restaurant_id)""",
    """CREATE TABLE orders (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	total NUMERIC(12, 2) NOT NULL, 
	delivery_address TEXT NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (total >= 0), 
	FOREIGN KEY(user_id) REFERENCES users (id)
)""",
    """CREATE INDEX ix_orders_user_created ON orders (user_id, created_at)""",
    """CREATE TABLE user_profiles (
	user_id INTEGER NOT NULL, 
	city VARCHAR(100) NOT NULL, 
	diet VARCHAR(20) NOT NULL, 
	allergens JSONB NOT NULL, 
	default_budget NUMERIC(12, 2) NOT NULL, 
	PRIMARY KEY (user_id), 
	CHECK (diet IN ('veg','nonveg','jain','eggetarian')), 
	CHECK (default_budget >= 0), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)""",
    """CREATE TABLE cart_items (
	id SERIAL NOT NULL, 
	cart_id INTEGER NOT NULL, 
	dish_id VARCHAR(30) NOT NULL, 
	quantity INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (cart_id, dish_id), 
	CHECK (quantity > 0), 
	FOREIGN KEY(cart_id) REFERENCES carts (id) ON DELETE CASCADE, 
	FOREIGN KEY(dish_id) REFERENCES dishes (id)
)""",
    """CREATE INDEX ix_cart_items_dish_id ON cart_items (dish_id)""",
    """CREATE TABLE order_confirmations (
	id VARCHAR(64) NOT NULL, 
	user_id INTEGER NOT NULL, 
	cart_id INTEGER NOT NULL, 
	cart_snapshot JSONB NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	consumed_at TIMESTAMP WITH TIME ZONE, 
	order_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(cart_id) REFERENCES carts (id) ON DELETE CASCADE, 
	UNIQUE (order_id), 
	FOREIGN KEY(order_id) REFERENCES orders (id)
)""",
    """CREATE INDEX ix_order_confirmations_cart_id ON order_confirmations (cart_id)""",
    """CREATE INDEX ix_order_confirmations_expires_at ON order_confirmations (expires_at)""",
    """CREATE INDEX ix_order_confirmations_user_id ON order_confirmations (user_id)""",
    """CREATE TABLE order_items (
	id SERIAL NOT NULL, 
	order_id INTEGER NOT NULL, 
	dish_id VARCHAR(30) NOT NULL, 
	dish_name VARCHAR(200) NOT NULL, 
	quantity INTEGER NOT NULL, 
	unit_price NUMERIC(12, 2) NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (quantity > 0 AND unit_price >= 0), 
	FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE CASCADE, 
	FOREIGN KEY(dish_id) REFERENCES dishes (id)
)""",
    """CREATE INDEX ix_order_items_dish_id ON order_items (dish_id)""",
    """CREATE INDEX ix_order_items_order_id ON order_items (order_id)""",
]

DOWN = [
    """DROP TABLE order_items""",
    """DROP TABLE order_confirmations""",
    """DROP TABLE cart_items""",
    """DROP TABLE user_profiles""",
    """DROP TABLE orders""",
    """DROP TABLE dishes""",
    """DROP TABLE carts""",
    """DROP TABLE addresses""",
    """DROP TABLE users""",
    """DROP TABLE restaurants""",
]

def upgrade():
    for statement in UP:
        op.execute(statement)

def downgrade():
    for statement in DOWN:
        op.execute(statement)
