-- Run as the pipeline database owner in a dedicated CRM database.
-- The role is selected only inside a bounded read-only transaction.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sf_studio_reader') THEN
        CREATE ROLE sf_studio_reader NOLOGIN;
    END IF;
END
$$;
GRANT sf_studio_reader TO CURRENT_USER;
GRANT USAGE ON SCHEMA public TO sf_studio_reader;
-- Existing installs may already have one or more of the pipeline tables.
-- db.py applies the same grant when creating new tables.
DO $$
DECLARE
    crm_table text;
BEGIN
    FOREACH crm_table IN ARRAY ARRAY['sf_accounts','sf_contacts','sf_opportunities','sf_field_history','sf_sync_history','sf_deletion_events']
    LOOP
        IF to_regclass('public.' || crm_table) IS NOT NULL THEN
            EXECUTE format('GRANT SELECT ON public.%I TO sf_studio_reader', crm_table);
        END IF;
    END LOOP;
END
$$;
