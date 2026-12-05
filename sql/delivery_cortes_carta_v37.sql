ALTER TABLE dbo.inv_orders ADD delivery_driver nvarchar(80) NULL,
    delivery_address nvarchar(200) NULL,
    delivery_cents bigint NOT NULL CONSTRAINT df_orders_delivery_cents DEFAULT 0
        CHECK (delivery_cents >= 0);
ALTER TABLE dbo.inv_returns ADD delivery_cents bigint NOT NULL CONSTRAINT df_returns_delivery_cents DEFAULT 0
    CHECK (delivery_cents >= 0);
ALTER TABLE dbo.inv_products ADD archived bit NOT NULL CONSTRAINT df_products_archived DEFAULT 0;
ALTER TABLE dbo.g_lines ADD chicken_breast int NULL, chicken_leg int NULL;
UPDATE dbo.juniors_version SET version=37 WHERE version=36;
