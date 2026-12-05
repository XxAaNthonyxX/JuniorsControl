ALTER TABLE dbo.inv_lots ADD chicken_cut varchar(8) NULL, source_lot_id bigint NULL REFERENCES dbo.inv_lots(id),
    CONSTRAINT ck_inv_lots_chicken_cut CHECK (chicken_cut IN ('pecho','pierna'));
ALTER TABLE dbo.inv_products ADD parent_product_id bigint NULL REFERENCES dbo.inv_products(id), chicken_cut varchar(8) NULL,
    CONSTRAINT ck_inv_products_chicken_cut CHECK ((parent_product_id IS NULL AND chicken_cut IS NULL)
        OR (parent_product_id IS NOT NULL AND chicken_cut IS NOT NULL AND chicken_cut IN ('pecho','pierna','mixto')));
UPDATE dbo.juniors_version SET version=30 WHERE version=29;
