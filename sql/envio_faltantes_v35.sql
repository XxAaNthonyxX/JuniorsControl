ALTER TABLE dbo.g_purchases ADD shortage_report_id bigint NULL REFERENCES dbo.g_reports(id);
GO
UPDATE p SET shortage_report_id=r.id FROM dbo.g_purchases p JOIN dbo.g_reports r ON r.purchase_id=p.id;
CREATE INDEX ix_purchases_shortage_report ON dbo.g_purchases(shortage_report_id) WHERE shortage_report_id IS NOT NULL;
UPDATE dbo.juniors_version SET version=35 WHERE version=34;
