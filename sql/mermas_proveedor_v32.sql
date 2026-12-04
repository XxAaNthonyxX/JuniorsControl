ALTER TABLE dbo.g_wastes ADD supplier_recognized bit NULL, supplier_name nvarchar(255) NULL,
    supplier_answered_at nvarchar(32) NULL, supplier_answered_by nvarchar(255) NULL;
ALTER TABLE dbo.g_receipts ADD replacement_waste_id bigint NULL REFERENCES dbo.g_wastes(id),
    CONSTRAINT ck_receipt_replacement_source CHECK (replacement_waste_id IS NULL OR replacement_for IS NULL);
UPDATE dbo.juniors_version SET version=32 WHERE version=31;
