ALTER TABLE dbo.inv_products ADD manual_stock_item_id bigint NULL REFERENCES dbo.inv_items(id),
    CONSTRAINT ck_inv_products_manual_drink CHECK (
        manual_stock_item_id IS NULL OR (category=N'Tragos' AND prep_area=N'Barra' AND parent_product_id IS NULL));

ALTER TABLE dbo.inv_lines ADD stock_manually_managed bit NOT NULL
    CONSTRAINT df_inv_lines_stock_manually_managed DEFAULT 0;

IF NOT EXISTS (SELECT 1 FROM dbo.menu_categories WHERE name=N'Tragos')
    INSERT INTO dbo.menu_categories(name) VALUES(N'Tragos');

UPDATE dbo.juniors_version SET version=38 WHERE version=37;
