ALTER TABLE dbo.g_incidents ADD
    supplier_outcome varchar(16) NULL CHECK (supplier_outcome IN ('replacement','refund','declined')),
    refund_cents bigint NULL CHECK (refund_cents > 0),
    refund_day nvarchar(10) NULL,
    refund_actor nvarchar(255) NULL,
    refund_reference nvarchar(255) NULL;

ALTER TABLE dbo.g_receipts ADD
    supplier_lot nvarchar(100) NULL,
    replacement_for bigint NULL REFERENCES dbo.g_incidents(id),
    replacement_purchase_id bigint NULL REFERENCES dbo.g_purchases(id),
    replacement_day nvarchar(10) NULL;

EXEC(N'CREATE INDEX IX_g_receipts_replacement ON dbo.g_receipts(replacement_for) WHERE replacement_for IS NOT NULL');
UPDATE dbo.juniors_version SET version=28 WHERE version=27;
