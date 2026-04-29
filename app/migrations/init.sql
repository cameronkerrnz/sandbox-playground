-- Schema for the sandbox playground application
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS job_groups (
    id VARCHAR(36) PRIMARY KEY DEFAULT uuid_generate_v4()::text,
    target_url TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    status VARCHAR(20) DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS sandbox_jobs (
    id VARCHAR(36) PRIMARY KEY DEFAULT uuid_generate_v4()::text,
    group_id VARCHAR(36) NOT NULL REFERENCES job_groups(id) ON DELETE CASCADE,
    sandbox_type VARCHAR(20) NOT NULL,
    status VARCHAR(20) DEFAULT 'pending',
    celery_task_id VARCHAR(255),
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    result_dir TEXT,
    screenshot_path TEXT,
    bats_output TEXT,
    bats_passed INTEGER,
    bats_failed INTEGER,
    error_message TEXT,
    log_output TEXT,
    renderer_type VARCHAR(20) DEFAULT 'playwright'
);

-- Create indexes (ignore if they already exist)
DO $$ BEGIN
    PERFORM 1 FROM pg_indexes WHERE indexname = 'idx_sandbox_jobs_group_id';
    IF NOT FOUND THEN
        CREATE INDEX idx_sandbox_jobs_group_id ON sandbox_jobs(group_id);
    END IF;
END $$;

DO $$ BEGIN
    PERFORM 1 FROM pg_indexes WHERE indexname = 'idx_sandbox_jobs_status';
    IF NOT FOUND THEN
        CREATE INDEX idx_sandbox_jobs_status ON sandbox_jobs(status);
    END IF;
END $$;

-- Migration: add columns that may not exist in older schemas
DO $$ BEGIN
    ALTER TABLE sandbox_jobs ADD COLUMN log_output TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

DO $$ BEGIN
    ALTER TABLE sandbox_jobs ADD COLUMN renderer_type VARCHAR(20) DEFAULT 'playwright';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
