CREATE TRIGGER orders_total_insert BEFORE INSERT ON orders
WHEN NEW.total_cents != NEW.subtotal_cents + NEW.shipping_cents + NEW.tax_cents
BEGIN SELECT RAISE(ABORT, 'order total does not equal its components'); END;
CREATE TRIGGER orders_total_update BEFORE UPDATE OF subtotal_cents, shipping_cents, tax_cents, total_cents ON orders
WHEN NEW.total_cents != NEW.subtotal_cents + NEW.shipping_cents + NEW.tax_cents
BEGIN SELECT RAISE(ABORT, 'order total does not equal its components'); END;
CREATE TRIGGER order_items_total_insert BEFORE INSERT ON order_items
WHEN NEW.line_total_cents != NEW.unit_price_cents * NEW.quantity
BEGIN SELECT RAISE(ABORT, 'order line total is invalid'); END;
CREATE TRIGGER order_items_total_update BEFORE UPDATE OF unit_price_cents, quantity, line_total_cents ON order_items
WHEN NEW.line_total_cents != NEW.unit_price_cents * NEW.quantity
BEGIN SELECT RAISE(ABORT, 'order line total is invalid'); END;
CREATE TRIGGER order_items_immutable BEFORE UPDATE ON order_items
BEGIN SELECT RAISE(ABORT, 'order item snapshots are immutable'); END;
CREATE TRIGGER payment_events_no_update BEFORE UPDATE ON payment_events
BEGIN SELECT RAISE(ABORT, 'payment events are immutable'); END;
CREATE TRIGGER payment_events_no_delete BEFORE DELETE ON payment_events
BEGIN SELECT RAISE(ABORT, 'payment events are immutable'); END;
CREATE TRIGGER quotes_immutable BEFORE UPDATE ON quotes
BEGIN SELECT RAISE(ABORT, 'quotes are immutable'); END;
