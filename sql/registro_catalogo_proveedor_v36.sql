ALTER TABLE dbo.g_supplier_prices ALTER COLUMN unit_cents bigint NULL;
UPDATE dbo.juniors_version SET version=36 WHERE version=35;
