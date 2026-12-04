ALTER TABLE dbo.inv_products ADD direct_delivery bit NOT NULL
    CONSTRAINT df_inv_products_direct_delivery DEFAULT 0;
UPDATE dbo.juniors_version SET version=29 WHERE version=28;
