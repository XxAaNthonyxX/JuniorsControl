ALTER TABLE dbo.g_incidents ADD
    loss_day nvarchar(10) NULL,
    reversal_day nvarchar(10) NULL;

UPDATE dbo.juniors_version SET version=26 WHERE version=25;
