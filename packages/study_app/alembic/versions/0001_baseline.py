"""Create the standalone PostgreSQL schema for a new study.

This snapshot is independent of the application models. Install the cyclic
foreign keys after all tables exist and drop them first on downgrade.
"""

from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE SEQUENCE cases_public_id_root_seq AS BIGINT MINVALUE 1 MAXVALUE 16777215 START WITH 1"
    )
    op.execute("""
        CREATE TABLE users (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            username VARCHAR(80) NOT NULL,
            email VARCHAR(255) NOT NULL,
            display_name VARCHAR(120) NOT NULL,
            display_timezone VARCHAR(120),
            password_hash VARCHAR(512) NOT NULL,
            is_active BOOLEAN NOT NULL,
            force_password_reset BOOLEAN NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT ck_users_username_lowercase CHECK (username = lower(username)),
            UNIQUE (username)
        )
        """)
    op.execute(
        "CREATE UNIQUE INDEX ix_users_email_lower_unique ON users (lower(email)) WHERE email IS NOT NULL"
    )
    op.execute("""
        CREATE TABLE study_blocks (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            block_id VARCHAR(80) NOT NULL,
            display_label VARCHAR(120) NOT NULL,
            start_at TIMESTAMP WITH TIME ZONE NOT NULL,
            end_at TIMESTAMP WITH TIME ZONE NOT NULL,
            intake_enabled BOOLEAN DEFAULT true NOT NULL,
            close_grace_minutes INTEGER NOT NULL,
            phase VARCHAR(32) NOT NULL,
            PRIMARY KEY (id),
            UNIQUE (block_id)
        )
        """)
    op.execute("CREATE UNIQUE INDEX ux_study_blocks_start_end ON study_blocks (start_at, end_at)")
    op.execute("""
        CREATE TABLE tasks (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            assignee_user_id UUID,
            current_work_artifact_id UUID,
            current_assignment_decision_id UUID,
            source_anes_a_final_id UUID,
            status VARCHAR(40) NOT NULL,
            due_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_case_role UNIQUE (case_id, role)
        )
        """)
    op.execute("CREATE INDEX ix_tasks_source_anes_a_final_id ON tasks (source_anes_a_final_id)")
    op.execute("""
        CREATE TABLE task_work_artifacts (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            case_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            owner_user_id UUID NOT NULL,
            status VARCHAR(32) NOT NULL,
            current_assignment_id UUID,
            work_kind VARCHAR(32) DEFAULT 'standard' NOT NULL,
            correction_request_id UUID,
            attribution_block_id UUID NOT NULL,
            created_by_assignment_id UUID,
            resumed_from_artifact_id UUID,
            task_step VARCHAR(80) NOT NULL,
            timer_state VARCHAR(32) NOT NULL,
            timing_evidence_contract VARCHAR(64) DEFAULT 'strict' NOT NULL,
            assigned_at TIMESTAMP WITH TIME ZONE,
            reason TEXT,
            legacy_timing_export_run_id UUID,
            legacy_timing_exported_at TIMESTAMP WITH TIME ZONE,
            legacy_timing_accepted_at TIMESTAMP WITH TIME ZONE,
            legacy_timing_accepted_by_user_id UUID,
            legacy_timing_acceptance_source VARCHAR(64),
            legacy_timing_acceptance_reason TEXT,
            opened_at TIMESTAMP WITH TIME ZONE,
            elapsed_timer_anchor_at TIMESTAMP WITH TIME ZONE,
            started_at TIMESTAMP WITH TIME ZONE,
            plan_completed_at TIMESTAMP WITH TIME ZONE,
            manual_chart_review_completed_at TIMESTAMP WITH TIME ZONE,
            initial_plan_completed_at TIMESTAMP WITH TIME ZONE,
            chat_ehr_chart_review_completed_at TIMESTAMP WITH TIME ZONE,
            updated_plan_completed_at TIMESTAMP WITH TIME ZONE,
            questionnaire_started_at TIMESTAMP WITH TIME ZONE,
            submitted_at TIMESTAMP WITH TIME ZONE,
            locked_at TIMESTAMP WITH TIME ZONE,
            draft_version INTEGER NOT NULL,
            final_version INTEGER NOT NULL,
            raw_elapsed_seconds INTEGER NOT NULL,
            system_active_seconds INTEGER NOT NULL,
            self_reported_inactive_seconds INTEGER NOT NULL,
            adjusted_active_seconds INTEGER NOT NULL,
            milestone_timings_json JSON NOT NULL,
            initial_plan_raw_elapsed_seconds INTEGER NOT NULL,
            initial_plan_active_seconds INTEGER NOT NULL,
            plan_completion_raw_elapsed_seconds INTEGER NOT NULL,
            plan_completion_active_seconds INTEGER NOT NULL,
            last_resumed_at TIMESTAMP WITH TIME ZONE,
            last_released_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            CONSTRAINT ck_task_work_artifacts_timer_counters_nonnegative CHECK (raw_elapsed_seconds >= 0 AND system_active_seconds >= 0 AND self_reported_inactive_seconds >= 0 AND adjusted_active_seconds >= 0 AND initial_plan_raw_elapsed_seconds >= 0 AND initial_plan_active_seconds >= 0 AND plan_completion_raw_elapsed_seconds >= 0 AND plan_completion_active_seconds >= 0)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_work_artifacts_correction_request_id ON task_work_artifacts (correction_request_id)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_task_work_artifacts_one_active_task ON task_work_artifacts (task_id) WHERE status = 'active'"
    )
    op.execute(
        "CREATE INDEX ix_task_work_artifacts_attribution_block_id ON task_work_artifacts (attribution_block_id)"
    )
    op.execute(
        "CREATE INDEX ix_task_work_artifacts_task_owner_status ON task_work_artifacts (task_id, owner_user_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_task_work_artifacts_current_assignment ON task_work_artifacts (current_assignment_id)"
    )
    op.execute("""
        CREATE TABLE task_finals (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            final_version INTEGER NOT NULL,
            supersedes_final_id UUID,
            correction_request_id UUID,
            submitted_by_user_id UUID NOT NULL,
            plan_text TEXT NOT NULL,
            form_json JSON NOT NULL,
            questionnaire_json JSON NOT NULL,
            submitted_at TIMESTAMP WITH TIME ZONE,
            lock_reason VARCHAR(120) NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_final_artifact_version UNIQUE (task_work_artifact_id, final_version)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_finals_correction_request_id ON task_finals (correction_request_id)"
    )
    op.execute("""
        CREATE TABLE task_correction_requests (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            case_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            status VARCHAR(32) NOT NULL,
            sequence INTEGER NOT NULL,
            requested_by_user_id UUID NOT NULL,
            assigned_to_user_id UUID NOT NULL,
            base_final_id UUID NOT NULL,
            base_artifact_id UUID NOT NULL,
            correction_artifact_id UUID,
            submitted_final_id UUID,
            effective_planning_block_id UUID,
            reason TEXT NOT NULL,
            instructions TEXT,
            opened_at TIMESTAMP WITH TIME ZONE NOT NULL,
            submitted_at TIMESTAMP WITH TIME ZONE,
            canceled_at TIMESTAMP WITH TIME ZONE,
            canceled_by_user_id UUID,
            cancel_reason TEXT,
            PRIMARY KEY (id),
            CONSTRAINT ck_task_correction_requests_sequence_positive CHECK (sequence >= 1)
        )
        """)
    op.execute(
        "CREATE UNIQUE INDEX ix_task_correction_requests_task_sequence ON task_correction_requests (task_id, sequence)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_task_correction_requests_one_open_task ON task_correction_requests (task_id) WHERE status = 'correction_open'"
    )
    op.execute(
        "CREATE INDEX ix_task_correction_requests_assigned_to ON task_correction_requests (assigned_to_user_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_task_correction_requests_status ON task_correction_requests (status)"
    )
    op.execute("""
        CREATE TABLE assignment_decisions (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            assigned_user_id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            assignment_kind VARCHAR(32) DEFAULT 'standard' NOT NULL,
            assignment_block_id UUID NOT NULL,
            decided_by_user_id UUID,
            decided_at TIMESTAMP WITH TIME ZONE,
            score_json JSON NOT NULL,
            reviewer_eligibility_status VARCHAR(32) NOT NULL,
            reviewer_eligibility_recorded_at TIMESTAMP WITH TIME ZONE,
            reviewer_eligibility_recorded_by_user_id UUID,
            reviewer_eligibility_note TEXT,
            published_at TIMESTAMP WITH TIME ZONE,
            released_at TIMESTAMP WITH TIME ZONE,
            ownership_ended_at TIMESTAMP WITH TIME ZONE,
            ownership_end_reason VARCHAR(32),
            replaces_assignment_id UUID,
            override_reason TEXT,
            PRIMARY KEY (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_assignment_decisions_assignment_block_id ON assignment_decisions (assignment_block_id)"
    )
    op.execute(
        "CREATE INDEX ix_assignment_decisions_assignment_kind ON assignment_decisions (assignment_kind)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_assignment_decisions_one_active_case_role ON assignment_decisions (case_id, role) WHERE ownership_ended_at IS NULL"
    )
    op.execute("""
        CREATE TABLE background_jobs (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            job_type VARCHAR(120) NOT NULL,
            status VARCHAR(32) NOT NULL,
            source VARCHAR(80),
            payload_json JSON NOT NULL,
            scheduled_at TIMESTAMP WITH TIME ZONE,
            started_at TIMESTAMP WITH TIME ZONE,
            finished_at TIMESTAMP WITH TIME ZONE,
            lease_owner VARCHAR(120),
            lease_expires_at TIMESTAMP WITH TIME ZONE,
            lease_heartbeat_at TIMESTAMP WITH TIME ZONE,
            error_text TEXT,
            PRIMARY KEY (id)
        )
        """)
    op.execute("CREATE INDEX ix_background_jobs_source ON background_jobs (source)")
    op.execute(
        "CREATE UNIQUE INDEX uq_background_jobs_active_job_type ON background_jobs (job_type) WHERE status IN ('pending', 'running')"
    )
    op.execute("""
        CREATE TABLE auth_login_attempts (
            id UUID NOT NULL,
            key VARCHAR(120) NOT NULL,
            occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
            PRIMARY KEY (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_auth_login_attempts_key_occurred_at ON auth_login_attempts (key, occurred_at)"
    )
    op.execute("""
        CREATE TABLE user_roles (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            role VARCHAR(20) NOT NULL,
            PRIMARY KEY (id),
            UNIQUE (user_id, role),
            FOREIGN KEY(user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE user_role_eligibility (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            active_secondary_review_pool BOOLEAN NOT NULL,
            PRIMARY KEY (id),
            UNIQUE (user_id),
            FOREIGN KEY(user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE user_notification_preferences (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            weekly_rater_status_email_enabled BOOLEAN DEFAULT true NOT NULL,
            updated_by_user_id UUID,
            PRIMARY KEY (id),
            UNIQUE (user_id),
            FOREIGN KEY(user_id) REFERENCES users (id),
            FOREIGN KEY(updated_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE sessions (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            token_hash VARCHAR(128) NOT NULL,
            issued_at TIMESTAMP WITH TIME ZONE,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            FOREIGN KEY(user_id) REFERENCES users (id),
            UNIQUE (token_hash)
        )
        """)
    op.execute("""
        CREATE TABLE password_reset_tokens (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            token_hash VARCHAR(128) NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            used_at TIMESTAMP WITH TIME ZONE,
            issued_by_user_id UUID,
            PRIMARY KEY (id),
            FOREIGN KEY(user_id) REFERENCES users (id),
            FOREIGN KEY(issued_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("CREATE INDEX ix_password_reset_tokens_user_id ON password_reset_tokens (user_id)")
    op.execute(
        "CREATE UNIQUE INDEX ix_password_reset_tokens_token_hash ON password_reset_tokens (token_hash)"
    )
    op.execute("""
        CREATE TABLE block_preview_snapshots (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            block_id UUID NOT NULL,
            payload_json JSON NOT NULL,
            generated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            generated_by_user_id UUID,
            source_block_updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            PRIMARY KEY (id),
            UNIQUE (block_id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(generated_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE cases (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            public_id_root BIGINT DEFAULT nextval('cases_public_id_root_seq'::regclass) NOT NULL,
            block_id UUID,
            accrual_block_id UUID,
            anes_a_user_id UUID NOT NULL,
            rater_service VARCHAR(64) NOT NULL,
            patient_mrn VARCHAR(64) NOT NULL,
            patient_first_name VARCHAR(120) NOT NULL,
            patient_last_name VARCHAR(120) NOT NULL,
            patient_dob DATE,
            index_accrued_at TIMESTAMP WITH TIME ZONE NOT NULL,
            procedure_date DATE NOT NULL,
            case_classification VARCHAR(32) NOT NULL,
            surgical_specialty VARCHAR(120) NOT NULL,
            procedure_name TEXT NOT NULL,
            case_identity_key VARCHAR(255),
            status VARCHAR(40) NOT NULL,
            subset_selected BOOLEAN,
            subset_locked_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            CONSTRAINT ck_cases_public_id_root_max CHECK (public_id_root <= 16777215),
            CONSTRAINT ck_cases_case_classification CHECK (case_classification IN ('outpatient_elective', 'inpatient_urgent')),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(accrual_block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(anes_a_user_id) REFERENCES users (id)
        )
        """)
    op.execute("ALTER SEQUENCE cases_public_id_root_seq OWNED BY cases.public_id_root")
    op.execute("CREATE UNIQUE INDEX ix_cases_case_identity_key ON cases (case_identity_key)")
    op.execute("CREATE UNIQUE INDEX ix_cases_public_id_root ON cases (public_id_root)")
    op.execute("""
        CREATE TABLE task_work_edit_leases (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            owner_user_id UUID NOT NULL,
            client_device_id VARCHAR(128) NOT NULL,
            client_session_id VARCHAR(128) NOT NULL,
            tab_instance_id VARCHAR(128) NOT NULL,
            lease_generation INTEGER NOT NULL,
            acquired_at TIMESTAMP WITH TIME ZONE NOT NULL,
            renewed_at TIMESTAMP WITH TIME ZONE NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            takeover_count INTEGER NOT NULL,
            last_takeover_at TIMESTAMP WITH TIME ZONE,
            last_takeover_by_user_id UUID,
            last_takeover_from_user_id UUID,
            last_takeover_from_client_device_id VARCHAR(128),
            last_takeover_from_client_session_id VARCHAR(128),
            last_takeover_from_tab_instance_id VARCHAR(128),
            last_takeover_reason TEXT,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_work_edit_leases_task_artifact UNIQUE (task_id, task_work_artifact_id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id),
            FOREIGN KEY(owner_user_id) REFERENCES users (id),
            FOREIGN KEY(last_takeover_by_user_id) REFERENCES users (id),
            FOREIGN KEY(last_takeover_from_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_work_edit_leases_expires_at ON task_work_edit_leases (expires_at)"
    )
    op.execute(
        "CREATE INDEX ix_task_work_edit_leases_owner ON task_work_edit_leases (owner_user_id, client_device_id, client_session_id, tab_instance_id)"
    )
    op.execute("""
        CREATE TABLE task_drafts (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            draft_version INTEGER NOT NULL,
            base_final_version INTEGER NOT NULL,
            plan_text TEXT NOT NULL,
            form_json JSON NOT NULL,
            questionnaire_json JSON NOT NULL,
            last_autosaved_at TIMESTAMP WITH TIME ZONE,
            editor_user_id UUID NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_draft_artifact_version UNIQUE (task_work_artifact_id, draft_version),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id),
            FOREIGN KEY(editor_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE terminal_workflow_commands (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            actor_user_id UUID NOT NULL,
            command_id VARCHAR(128) NOT NULL,
            command_type VARCHAR(80) NOT NULL,
            material_schema_version INTEGER NOT NULL,
            request_material_json JSON NOT NULL,
            request_fingerprint VARCHAR(64) NOT NULL,
            status VARCHAR(32) NOT NULL,
            lease_identity_json JSON NOT NULL,
            expected_task_work_artifact_id UUID,
            expected_final_version INTEGER NOT NULL,
            expected_draft_version INTEGER,
            form_json JSON NOT NULL,
            questionnaire_json JSON NOT NULL,
            plan_text TEXT NOT NULL,
            timer_events_json JSON NOT NULL,
            timer_snapshot_json JSON,
            result_json JSON NOT NULL,
            execution_generation INTEGER DEFAULT '0' NOT NULL,
            error_code VARCHAR(64),
            error_message TEXT,
            received_at TIMESTAMP WITH TIME ZONE NOT NULL,
            lease_validated_at TIMESTAMP WITH TIME ZONE,
            started_at TIMESTAMP WITH TIME ZONE,
            completed_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            CONSTRAINT uq_terminal_workflow_commands_task_actor_command UNIQUE (task_id, actor_user_id, command_id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id),
            FOREIGN KEY(expected_task_work_artifact_id) REFERENCES task_work_artifacts (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_terminal_workflow_commands_task_status ON terminal_workflow_commands (task_id, status)"
    )
    op.execute("""
        CREATE TABLE task_timing_evidence_issues (
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            actor_user_id UUID NOT NULL,
            command_id VARCHAR(128) NOT NULL,
            command_type VARCHAR(80) NOT NULL,
            timing_phase VARCHAR(80) NOT NULL,
            reason VARCHAR(160) NOT NULL,
            diagnostic_counts_json JSON NOT NULL,
            diagnostics_json JSON NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_timing_evidence_issues_command_phase UNIQUE (task_id, actor_user_id, command_id, timing_phase),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_timing_evidence_issues_artifact_phase ON task_timing_evidence_issues (task_work_artifact_id, timing_phase)"
    )
    op.execute("""
        CREATE TABLE task_events (
            id UUID NOT NULL,
            task_id UUID NOT NULL,
            task_work_artifact_id UUID,
            event_type VARCHAR(64) NOT NULL,
            actor_user_id UUID,
            activity_id UUID,
            client_event_id VARCHAR(128),
            client_id VARCHAR(128),
            client_session_id VARCHAR(128),
            client_sequence INTEGER,
            client_occurred_at TIMESTAMP WITH TIME ZONE,
            client_sent_at TIMESTAMP WITH TIME ZONE,
            server_received_at TIMESTAMP WITH TIME ZONE NOT NULL,
            occurred_at TIMESTAMP WITH TIME ZONE,
            payload_json JSON NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_task_events_scope_activity_id UNIQUE (task_id, task_work_artifact_id, actor_user_id, activity_id),
            CONSTRAINT uq_task_events_scope_client_event_id UNIQUE (task_id, task_work_artifact_id, actor_user_id, client_event_id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_events_task_client_sequence ON task_events (task_id, client_id, client_sequence)"
    )
    op.execute(
        "CREATE INDEX ix_task_events_task_work_artifact_id ON task_events (task_work_artifact_id)"
    )
    op.execute("""
        CREATE TABLE export_runs (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            export_type VARCHAR(80) NOT NULL,
            status VARCHAR(32) NOT NULL,
            persistence_target VARCHAR(16) DEFAULT 'primary' NOT NULL,
            artifact_path VARCHAR(512),
            content_hash VARCHAR(128) NOT NULL,
            size_bytes INTEGER NOT NULL,
            background_job_id UUID,
            previous_export_run_id UUID,
            error_text TEXT,
            PRIMARY KEY (id),
            FOREIGN KEY(background_job_id) REFERENCES background_jobs (id),
            FOREIGN KEY(previous_export_run_id) REFERENCES export_runs (id)
        )
        """)
    op.execute("CREATE INDEX ix_export_runs_background_job_id ON export_runs (background_job_id)")
    op.execute(
        "CREATE UNIQUE INDEX ux_export_runs_background_job_type ON export_runs (background_job_id, export_type, persistence_target) WHERE background_job_id IS NOT NULL"
    )
    op.execute("""
        CREATE TABLE runtime_settings (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            settings_key VARCHAR(32) NOT NULL,
            scheduler_enabled BOOLEAN NOT NULL,
            auto_overdue_scan_enabled BOOLEAN NOT NULL,
            auto_nightly_exports_enabled BOOLEAN NOT NULL,
            auto_pg_dump_enabled BOOLEAN NOT NULL,
            auto_rater_status_emails_enabled BOOLEAN DEFAULT true NOT NULL,
            study_goal_email_notifications_enabled BOOLEAN DEFAULT true NOT NULL,
            overdue_scan_interval_minutes INTEGER NOT NULL,
            nightly_exports_time_local VARCHAR(8) NOT NULL,
            nightly_pg_dump_time_local VARCHAR(8) NOT NULL,
            primary_export_dir VARCHAR(1024),
            backup_dir VARCHAR(1024),
            secondary_export_dir VARCHAR(1024),
            secondary_backup_dir VARCHAR(1024),
            json_export_enabled BOOLEAN NOT NULL,
            jsonl_export_enabled BOOLEAN NOT NULL,
            csv_export_enabled BOOLEAN NOT NULL,
            parquet_export_enabled BOOLEAN NOT NULL,
            pg_dump_enabled BOOLEAN NOT NULL,
            component_1_goal_cases INTEGER DEFAULT '250' NOT NULL,
            component_2_goal_cases INTEGER DEFAULT '60' NOT NULL,
            component_3_goal_cases INTEGER DEFAULT '60' NOT NULL,
            component_4_goal_cases INTEGER DEFAULT '60' NOT NULL,
            anes_a_goal_pause_goal_cases INTEGER,
            personal_goal_anes_a_cases INTEGER DEFAULT '8' NOT NULL,
            personal_goal_anes_b_cases INTEGER DEFAULT '8' NOT NULL,
            personal_goal_anes_c_cases INTEGER DEFAULT '2' NOT NULL,
            personal_goal_anes_d_cases INTEGER DEFAULT '2' NOT NULL,
            future_auto_created_blocks_intake_enabled BOOLEAN DEFAULT true NOT NULL,
            study_time_override_utc TIMESTAMP WITH TIME ZONE,
            study_time_changed_at_real_utc TIMESTAMP WITH TIME ZONE,
            study_time_changed_by_user_id UUID,
            updated_by_user_id UUID,
            PRIMARY KEY (id),
            UNIQUE (settings_key),
            FOREIGN KEY(study_time_changed_by_user_id) REFERENCES users (id),
            FOREIGN KEY(updated_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE study_goal_milestones (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            goal_key VARCHAR(80) NOT NULL,
            goal_value INTEGER NOT NULL,
            reached_count INTEGER NOT NULL,
            progress_snapshot_json JSON NOT NULL,
            reached_at TIMESTAMP WITH TIME ZONE NOT NULL,
            detected_at TIMESTAMP WITH TIME ZONE NOT NULL,
            trigger_source VARCHAR(80) NOT NULL,
            actor_user_id UUID,
            PRIMARY KEY (id),
            CONSTRAINT uq_study_goal_milestones_goal_key_value UNIQUE (goal_key, goal_value),
            FOREIGN KEY(actor_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_study_goal_milestones_reached_at ON study_goal_milestones (reached_at)"
    )
    op.execute("""
        CREATE TABLE rater_status_email_deliveries (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            period_start_local DATE NOT NULL,
            period_end_local_exclusive DATE NOT NULL,
            timezone VARCHAR(120) NOT NULL,
            status VARCHAR(32) NOT NULL,
            not_before TIMESTAMP WITH TIME ZONE NOT NULL,
            attempt_count INTEGER NOT NULL,
            last_attempt_at TIMESTAMP WITH TIME ZONE,
            next_attempt_at TIMESTAMP WITH TIME ZONE,
            sent_at TIMESTAMP WITH TIME ZONE,
            subject VARCHAR(255),
            text_body TEXT,
            error_text TEXT,
            trigger_sources_json JSON NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_rater_status_email_delivery_user_period UNIQUE (user_id, period_start_local, period_end_local_exclusive),
            FOREIGN KEY(user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_rater_status_email_deliveries_user ON rater_status_email_deliveries (user_id)"
    )
    op.execute(
        "CREATE INDEX ix_rater_status_email_deliveries_status_due ON rater_status_email_deliveries (status, next_attempt_at)"
    )
    op.execute("""
        CREATE TABLE admin_notifications (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            severity VARCHAR(16) NOT NULL,
            category VARCHAR(64) NOT NULL,
            fingerprint VARCHAR(255),
            title VARCHAR(255) NOT NULL,
            message TEXT NOT NULL,
            action_path VARCHAR(512),
            entity_type VARCHAR(64),
            entity_id VARCHAR(128),
            created_by_user_id UUID,
            occurrence_count INTEGER NOT NULL,
            last_occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
            read_at TIMESTAMP WITH TIME ZONE,
            dismissed_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            FOREIGN KEY(created_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE block_planning_accepted_versions (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            block_id UUID NOT NULL,
            version_number INTEGER NOT NULL,
            base_accepted_version_id UUID,
            source_preview_snapshot_id UUID,
            source_preview_generated_at TIMESTAMP WITH TIME ZONE,
            source_block_updated_at TIMESTAMP WITH TIME ZONE,
            exclusions_json JSON NOT NULL,
            planner_inputs_json JSON NOT NULL,
            planned_assignments_json JSON NOT NULL,
            accepted_at TIMESTAMP WITH TIME ZONE NOT NULL,
            accepted_by_user_id UUID,
            published_at TIMESTAMP WITH TIME ZONE,
            published_by_user_id UUID,
            PRIMARY KEY (id),
            CONSTRAINT uq_block_planning_accepted_versions_block_version UNIQUE (block_id, version_number),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(base_accepted_version_id) REFERENCES block_planning_accepted_versions (id),
            FOREIGN KEY(source_preview_snapshot_id) REFERENCES block_preview_snapshots (id),
            FOREIGN KEY(accepted_by_user_id) REFERENCES users (id),
            FOREIGN KEY(published_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE task_assignment_restrictions (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            block_id UUID,
            role VARCHAR(4) NOT NULL,
            task_key VARCHAR(64) NOT NULL,
            restricted_user_id UUID NOT NULL,
            status VARCHAR(32) NOT NULL,
            source VARCHAR(32) NOT NULL,
            reason_code VARCHAR(64) NOT NULL,
            reason_note TEXT NOT NULL,
            created_by_user_id UUID,
            resolved_by_user_id UUID,
            resolved_at TIMESTAMP WITH TIME ZONE,
            resolution_note TEXT NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(restricted_user_id) REFERENCES users (id),
            FOREIGN KEY(created_by_user_id) REFERENCES users (id),
            FOREIGN KEY(resolved_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_assignment_restrictions_case_task_status ON task_assignment_restrictions (case_id, task_key, status)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_task_assignment_restrictions_active_unique ON task_assignment_restrictions (case_id, task_key, restricted_user_id) WHERE status = 'active'"
    )
    op.execute(
        "CREATE INDEX ix_task_assignment_restrictions_block_status ON task_assignment_restrictions (block_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_task_assignment_restrictions_restricted_user_status ON task_assignment_restrictions (restricted_user_id, status)"
    )
    op.execute("""
        CREATE TABLE task_assignment_exposure_overrides (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            block_id UUID,
            role VARCHAR(4) NOT NULL,
            task_key VARCHAR(64) NOT NULL,
            evaluator_user_id UUID NOT NULL,
            exposure_source VARCHAR(64) NOT NULL,
            mode VARCHAR(64) NOT NULL,
            status VARCHAR(32) NOT NULL,
            reason TEXT NOT NULL,
            created_by_user_id UUID,
            applied_by_user_id UUID,
            applied_at TIMESTAMP WITH TIME ZONE,
            resolved_by_user_id UUID,
            resolved_at TIMESTAMP WITH TIME ZONE,
            resolution_note TEXT NOT NULL,
            target_task_id UUID,
            target_assignment_decision_id UUID,
            source_assignment_decision_id UUID,
            source_task_work_artifact_id UUID,
            metadata_json JSON NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(evaluator_user_id) REFERENCES users (id),
            FOREIGN KEY(created_by_user_id) REFERENCES users (id),
            FOREIGN KEY(applied_by_user_id) REFERENCES users (id),
            FOREIGN KEY(resolved_by_user_id) REFERENCES users (id),
            FOREIGN KEY(target_task_id) REFERENCES tasks (id),
            FOREIGN KEY(target_assignment_decision_id) REFERENCES assignment_decisions (id),
            FOREIGN KEY(source_assignment_decision_id) REFERENCES assignment_decisions (id),
            FOREIGN KEY(source_task_work_artifact_id) REFERENCES task_work_artifacts (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_task_assignment_exposure_overrides_case_task_status ON task_assignment_exposure_overrides (case_id, task_key, status)"
    )
    op.execute(
        "CREATE INDEX ix_task_assignment_exposure_overrides_block_status ON task_assignment_exposure_overrides (block_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_task_assignment_exposure_overrides_evaluator_status ON task_assignment_exposure_overrides (evaluator_user_id, status)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_task_assignment_exposure_overrides_active_unique ON task_assignment_exposure_overrides (case_id, task_key, evaluator_user_id, exposure_source) WHERE status = 'active'"
    )
    op.execute("""
        CREATE TABLE case_participants (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            user_id UUID NOT NULL,
            added_by_user_id UUID,
            added_at TIMESTAMP WITH TIME ZONE NOT NULL,
            removed_by_user_id UUID,
            removed_at TIMESTAMP WITH TIME ZONE,
            removal_reason TEXT,
            PRIMARY KEY (id),
            CONSTRAINT uq_case_participant UNIQUE (case_id, user_id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(user_id) REFERENCES users (id),
            FOREIGN KEY(added_by_user_id) REFERENCES users (id),
            FOREIGN KEY(removed_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE case_artifacts (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            manual_chart_review_json JSON NOT NULL,
            chat_ehr_chart_review_raw_text TEXT NOT NULL,
            chat_ehr_chart_review_structured_json JSON NOT NULL,
            study_prompt_text TEXT NOT NULL,
            PRIMARY KEY (id),
            UNIQUE (case_id),
            FOREIGN KEY(case_id) REFERENCES cases (id)
        )
        """)
    op.execute("""
        CREATE TABLE secondary_workflow_query_summaries (
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            task_uuid UUID,
            visible_finding_status VARCHAR(32) NOT NULL,
            visible_primary_finding_code VARCHAR(80),
            visible_finding_categories JSON NOT NULL,
            public_admin_action_status VARCHAR(48) NOT NULL,
            public_lifecycle_issue_status VARCHAR(16) NOT NULL,
            has_visible_lifecycle_finding BOOLEAN NOT NULL,
            has_visible_lifecycle_action BOOLEAN NOT NULL,
            has_visible_needs_reassignment BOOLEAN NOT NULL,
            has_visible_assignment_concern_escalated BOOLEAN NOT NULL,
            has_visible_protocol_deviation BOOLEAN NOT NULL,
            has_visible_blocking_integrity BOOLEAN NOT NULL,
            has_visible_lifecycle_issue BOOLEAN NOT NULL,
            internal_finding_status VARCHAR(32) NOT NULL,
            internal_primary_finding_code VARCHAR(80),
            internal_finding_categories JSON NOT NULL,
            internal_admin_action_status VARCHAR(48) NOT NULL,
            internal_lifecycle_issue_status VARCHAR(16) NOT NULL,
            has_internal_lifecycle_finding BOOLEAN NOT NULL,
            has_internal_lifecycle_action BOOLEAN NOT NULL,
            has_internal_needs_reassignment BOOLEAN NOT NULL,
            has_internal_assignment_concern_escalated BOOLEAN NOT NULL,
            has_internal_protocol_deviation BOOLEAN NOT NULL,
            has_internal_blocking_integrity BOOLEAN NOT NULL,
            has_internal_pending_reviewer_concern BOOLEAN NOT NULL,
            has_internal_lifecycle_issue BOOLEAN NOT NULL,
            visible_admin_action_sort_priority INTEGER NOT NULL,
            refreshed_at TIMESTAMP WITH TIME ZONE NOT NULL,
            summary_schema_version INTEGER DEFAULT 1 NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_swqs_case_role UNIQUE (case_id, role),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(task_uuid) REFERENCES tasks (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_swqs_visible_lifecycle_action ON secondary_workflow_query_summaries (case_id) WHERE has_visible_lifecycle_action"
    )
    op.execute(
        "CREATE INDEX ix_swqs_visible_assignment_concern_escalated ON secondary_workflow_query_summaries (case_id) WHERE has_visible_assignment_concern_escalated"
    )
    op.execute(
        "CREATE INDEX ix_swqs_role_public_action ON secondary_workflow_query_summaries (role, public_admin_action_status)"
    )
    op.execute(
        "CREATE INDEX ix_swqs_visible_needs_reassignment ON secondary_workflow_query_summaries (case_id) WHERE has_visible_needs_reassignment"
    )
    op.execute(
        "CREATE INDEX ix_swqs_public_action_case ON secondary_workflow_query_summaries (public_admin_action_status, case_id)"
    )
    op.execute("CREATE INDEX ix_swqs_task_uuid ON secondary_workflow_query_summaries (task_uuid)")
    op.execute("CREATE INDEX ix_swqs_case_id ON secondary_workflow_query_summaries (case_id)")
    op.execute(
        "CREATE INDEX ix_swqs_visible_protocol_deviation ON secondary_workflow_query_summaries (case_id) WHERE has_visible_protocol_deviation"
    )
    op.execute("""
        CREATE TABLE subset_decisions (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            selected BOOLEAN NOT NULL,
            algorithm_snapshot_json JSON NOT NULL,
            decided_by_user_id UUID,
            decided_at TIMESTAMP WITH TIME ZONE,
            override_reason TEXT,
            PRIMARY KEY (id),
            UNIQUE (case_id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(decided_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE reviewer_assignment_concerns (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            kind VARCHAR(64) NOT NULL,
            task_id UUID NOT NULL,
            case_id UUID NOT NULL,
            assignment_decision_id UUID NOT NULL,
            task_work_artifact_id UUID NOT NULL,
            reviewer_user_id UUID NOT NULL,
            participant_user_id UUID,
            source_user_id UUID,
            opened_by_user_id UUID,
            superseded_by_concern_id UUID,
            status VARCHAR(48) NOT NULL,
            opened_at TIMESTAMP WITH TIME ZONE NOT NULL,
            response_due_at TIMESTAMP WITH TIME ZONE,
            escalated_at TIMESTAMP WITH TIME ZONE,
            resolved_at TIMESTAMP WITH TIME ZONE,
            superseded_at TIMESTAMP WITH TIME ZONE,
            resolved_by_user_id UUID,
            resolution_reason TEXT,
            PRIMARY KEY (id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(assignment_decision_id) REFERENCES assignment_decisions (id),
            FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id),
            FOREIGN KEY(reviewer_user_id) REFERENCES users (id),
            FOREIGN KEY(participant_user_id) REFERENCES users (id),
            FOREIGN KEY(source_user_id) REFERENCES users (id),
            FOREIGN KEY(opened_by_user_id) REFERENCES users (id),
            FOREIGN KEY(superseded_by_concern_id) REFERENCES reviewer_assignment_concerns (id),
            FOREIGN KEY(resolved_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_reviewer_assignment_concerns_task_status_opened ON reviewer_assignment_concerns (task_id, status, opened_at)"
    )
    op.execute(
        "CREATE INDEX ix_reviewer_assignment_concerns_assignment_artifact_status ON reviewer_assignment_concerns (assignment_decision_id, task_work_artifact_id, status)"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_reviewer_assignment_concerns_one_open_artifact ON reviewer_assignment_concerns (task_work_artifact_id) WHERE status IN ('pending_reviewer_response', 'escalated_to_admin')"
    )
    op.execute(
        "CREATE INDEX ix_reviewer_assignment_concerns_case_participant_status ON reviewer_assignment_concerns (case_id, participant_user_id, status)"
    )
    op.execute("""
        CREATE TABLE case_events (
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            event_type VARCHAR(64) NOT NULL,
            actor_user_id UUID,
            occurred_at TIMESTAMP WITH TIME ZONE,
            payload_json JSON NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE system_events (
            id UUID NOT NULL,
            event_type VARCHAR(64) NOT NULL,
            actor_user_id UUID,
            case_id UUID,
            task_id UUID,
            block_id UUID,
            occurred_at TIMESTAMP WITH TIME ZONE,
            payload_json JSON NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id)
        )
        """)
    op.execute("CREATE INDEX ix_system_events_block_id ON system_events (block_id)")
    op.execute(
        "CREATE INDEX ix_system_events_protocol_deviation_case ON system_events (case_id) WHERE event_type = 'PROTOCOL_DEVIATION_RECORDED' AND case_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX ix_system_events_protocol_deviation_task_case ON system_events (task_id, case_id) WHERE event_type = 'PROTOCOL_DEVIATION_RECORDED' AND task_id IS NOT NULL AND case_id IS NOT NULL"
    )
    op.execute("CREATE INDEX ix_system_events_task_id ON system_events (task_id)")
    op.execute("CREATE INDEX ix_system_events_case_id ON system_events (case_id)")
    op.execute("""
        CREATE TABLE study_goal_email_deliveries (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            milestone_id UUID NOT NULL,
            recipient_email VARCHAR(255) NOT NULL,
            normalized_recipient_email VARCHAR(255) NOT NULL,
            status VARCHAR(32) NOT NULL,
            attempt_count INTEGER NOT NULL,
            last_attempt_at TIMESTAMP WITH TIME ZONE,
            next_attempt_at TIMESTAMP WITH TIME ZONE,
            sent_at TIMESTAMP WITH TIME ZONE,
            subject VARCHAR(255) NOT NULL,
            text_body TEXT NOT NULL,
            error_text TEXT,
            PRIMARY KEY (id),
            CONSTRAINT uq_study_goal_email_delivery_milestone_recipient UNIQUE (milestone_id, normalized_recipient_email),
            FOREIGN KEY(milestone_id) REFERENCES study_goal_milestones (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_study_goal_email_deliveries_milestone ON study_goal_email_deliveries (milestone_id)"
    )
    op.execute(
        "CREATE INDEX ix_study_goal_email_deliveries_status_due ON study_goal_email_deliveries (status, next_attempt_at)"
    )
    op.execute("""
        CREATE TABLE block_planning_drafts (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            block_id UUID NOT NULL,
            base_accepted_version_id UUID,
            source_preview_snapshot_id UUID,
            source_preview_generated_at TIMESTAMP WITH TIME ZONE,
            source_block_updated_at TIMESTAMP WITH TIME ZONE,
            exclusions_json JSON NOT NULL,
            planner_inputs_json JSON NOT NULL,
            planned_assignments_json JSON NOT NULL,
            generated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            generated_by_user_id UUID,
            PRIMARY KEY (id),
            UNIQUE (block_id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(base_accepted_version_id) REFERENCES block_planning_accepted_versions (id),
            FOREIGN KEY(source_preview_snapshot_id) REFERENCES block_preview_snapshots (id),
            FOREIGN KEY(generated_by_user_id) REFERENCES users (id)
        )
        """)
    op.execute("""
        CREATE TABLE assignment_queue_items (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            task_id UUID,
            case_id UUID NOT NULL,
            block_id UUID NOT NULL,
            role VARCHAR(4) NOT NULL,
            status VARCHAR(32) NOT NULL,
            reason VARCHAR(64) NOT NULL,
            source_assignment_decision_id UUID,
            source_snapshot_id UUID,
            resolved_by_snapshot_id UUID,
            metadata_json JSON NOT NULL,
            opened_at TIMESTAMP WITH TIME ZONE NOT NULL,
            resolved_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            FOREIGN KEY(task_id) REFERENCES tasks (id),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(block_id) REFERENCES study_blocks (id),
            FOREIGN KEY(source_assignment_decision_id) REFERENCES assignment_decisions (id),
            FOREIGN KEY(source_snapshot_id) REFERENCES block_planning_accepted_versions (id),
            FOREIGN KEY(resolved_by_snapshot_id) REFERENCES block_planning_accepted_versions (id)
        )
        """)
    op.execute(
        "CREATE UNIQUE INDEX uq_assignment_queue_items_open_case_role ON assignment_queue_items (case_id, role) WHERE status = 'open'"
    )
    op.execute(
        "CREATE INDEX ix_assignment_queue_items_task_id_status ON assignment_queue_items (task_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_assignment_queue_items_case_role_status ON assignment_queue_items (case_id, role, status)"
    )
    op.execute(
        "CREATE INDEX ix_assignment_queue_items_block_id_status ON assignment_queue_items (block_id, status)"
    )
    op.execute("""
        CREATE TABLE reviewer_assignment_concern_events (
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            id UUID NOT NULL,
            concern_id UUID NOT NULL,
            event_type VARCHAR(64) NOT NULL,
            actor_user_id UUID,
            occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
            from_status VARCHAR(48),
            to_status VARCHAR(48),
            reason TEXT,
            payload_json JSON NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(concern_id) REFERENCES reviewer_assignment_concerns (id),
            FOREIGN KEY(actor_user_id) REFERENCES users (id)
        )
        """)
    op.execute(
        "CREATE INDEX ix_reviewer_assignment_concern_events_concern_occurred ON reviewer_assignment_concern_events (concern_id, occurred_at)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_created_by_assignment_id FOREIGN KEY(created_by_assignment_id) REFERENCES assignment_decisions (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_task_work_artifact_id FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_attribution_block_id FOREIGN KEY(attribution_block_id) REFERENCES study_blocks (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_case_id FOREIGN KEY(case_id) REFERENCES cases (id)"
    )
    op.execute(
        "ALTER TABLE task_finals ADD CONSTRAINT task_finals_submitted_by_user_id FOREIGN KEY(submitted_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_replaces_assignment_id FOREIGN KEY(replaces_assignment_id) REFERENCES assignment_decisions (id)"
    )
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT tasks_current_work_artifact_id FOREIGN KEY(current_work_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_submitted_final_id FOREIGN KEY(submitted_final_id) REFERENCES task_finals (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_reviewer_eligibility_recorded_by_user_id FOREIGN KEY(reviewer_eligibility_recorded_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_base_final_id FOREIGN KEY(base_final_id) REFERENCES task_finals (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_decided_by_user_id FOREIGN KEY(decided_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_owner_user_id FOREIGN KEY(owner_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_finals ADD CONSTRAINT task_finals_task_id FOREIGN KEY(task_id) REFERENCES tasks (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_case_id FOREIGN KEY(case_id) REFERENCES cases (id)"
    )
    op.execute(
        "ALTER TABLE task_finals ADD CONSTRAINT task_finals_correction_request_id FOREIGN KEY(correction_request_id) REFERENCES task_correction_requests (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_task_id FOREIGN KEY(task_id) REFERENCES tasks (id)"
    )
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT tasks_current_assignment_decision_id FOREIGN KEY(current_assignment_decision_id) REFERENCES assignment_decisions (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_legacy_timing_accepted_by_user_id FOREIGN KEY(legacy_timing_accepted_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_assigned_to_user_id FOREIGN KEY(assigned_to_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_finals ADD CONSTRAINT task_finals_task_work_artifact_id FOREIGN KEY(task_work_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_current_assignment_id FOREIGN KEY(current_assignment_id) REFERENCES assignment_decisions (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_effective_planning_block_id FOREIGN KEY(effective_planning_block_id) REFERENCES study_blocks (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_assignment_block_id FOREIGN KEY(assignment_block_id) REFERENCES study_blocks (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_task_id FOREIGN KEY(task_id) REFERENCES tasks (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_legacy_timing_export_run_id FOREIGN KEY(legacy_timing_export_run_id) REFERENCES export_runs (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_base_artifact_id FOREIGN KEY(base_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE task_finals ADD CONSTRAINT task_finals_supersedes_final_id FOREIGN KEY(supersedes_final_id) REFERENCES task_finals (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_case_id FOREIGN KEY(case_id) REFERENCES cases (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_correction_request_id FOREIGN KEY(correction_request_id) REFERENCES task_correction_requests (id)"
    )
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT tasks_source_anes_a_final_id FOREIGN KEY(source_anes_a_final_id) REFERENCES task_finals (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_requested_by_user_id FOREIGN KEY(requested_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE assignment_decisions ADD CONSTRAINT assignment_decisions_assigned_user_id FOREIGN KEY(assigned_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_canceled_by_user_id FOREIGN KEY(canceled_by_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_resumed_from_artifact_id FOREIGN KEY(resumed_from_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT tasks_case_id FOREIGN KEY(case_id) REFERENCES cases (id)"
    )
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT tasks_assignee_user_id FOREIGN KEY(assignee_user_id) REFERENCES users (id)"
    )
    op.execute(
        "ALTER TABLE task_correction_requests ADD CONSTRAINT task_correction_requests_correction_artifact_id FOREIGN KEY(correction_artifact_id) REFERENCES task_work_artifacts (id)"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts ADD CONSTRAINT task_work_artifacts_task_id FOREIGN KEY(task_id) REFERENCES tasks (id)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_created_by_assignment_id"
    )
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_task_work_artifact_id"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_attribution_block_id"
    )
    op.execute("ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_case_id")
    op.execute("ALTER TABLE task_finals DROP CONSTRAINT task_finals_submitted_by_user_id")
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_replaces_assignment_id"
    )
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_current_work_artifact_id")
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_submitted_final_id"
    )
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_reviewer_eligibility_recorded_by_user_id"
    )
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_base_final_id"
    )
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_decided_by_user_id"
    )
    op.execute("ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_owner_user_id")
    op.execute("ALTER TABLE task_finals DROP CONSTRAINT task_finals_task_id")
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_case_id"
    )
    op.execute("ALTER TABLE task_finals DROP CONSTRAINT task_finals_correction_request_id")
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_task_id"
    )
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_current_assignment_decision_id")
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_legacy_timing_accepted_by_user_id"
    )
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_assigned_to_user_id"
    )
    op.execute("ALTER TABLE task_finals DROP CONSTRAINT task_finals_task_work_artifact_id")
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_current_assignment_id"
    )
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_effective_planning_block_id"
    )
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_assignment_block_id"
    )
    op.execute("ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_task_id")
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_legacy_timing_export_run_id"
    )
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_base_artifact_id"
    )
    op.execute("ALTER TABLE task_finals DROP CONSTRAINT task_finals_supersedes_final_id")
    op.execute("ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_case_id")
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_correction_request_id"
    )
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_source_anes_a_final_id")
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_requested_by_user_id"
    )
    op.execute(
        "ALTER TABLE assignment_decisions DROP CONSTRAINT assignment_decisions_assigned_user_id"
    )
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_canceled_by_user_id"
    )
    op.execute(
        "ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_resumed_from_artifact_id"
    )
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_case_id")
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_assignee_user_id")
    op.execute(
        "ALTER TABLE task_correction_requests DROP CONSTRAINT task_correction_requests_correction_artifact_id"
    )
    op.execute("ALTER TABLE task_work_artifacts DROP CONSTRAINT task_work_artifacts_task_id")
    op.execute("DROP TABLE reviewer_assignment_concern_events")
    op.execute("DROP TABLE assignment_queue_items")
    op.execute("DROP TABLE block_planning_drafts")
    op.execute("DROP TABLE study_goal_email_deliveries")
    op.execute("DROP TABLE system_events")
    op.execute("DROP TABLE case_events")
    op.execute("DROP TABLE reviewer_assignment_concerns")
    op.execute("DROP TABLE subset_decisions")
    op.execute("DROP TABLE secondary_workflow_query_summaries")
    op.execute("DROP TABLE case_artifacts")
    op.execute("DROP TABLE case_participants")
    op.execute("DROP TABLE task_assignment_exposure_overrides")
    op.execute("DROP TABLE task_assignment_restrictions")
    op.execute("DROP TABLE block_planning_accepted_versions")
    op.execute("DROP TABLE admin_notifications")
    op.execute("DROP TABLE rater_status_email_deliveries")
    op.execute("DROP TABLE study_goal_milestones")
    op.execute("DROP TABLE runtime_settings")
    op.execute("DROP TABLE export_runs")
    op.execute("DROP TABLE task_events")
    op.execute("DROP TABLE task_timing_evidence_issues")
    op.execute("DROP TABLE terminal_workflow_commands")
    op.execute("DROP TABLE task_drafts")
    op.execute("DROP TABLE task_work_edit_leases")
    op.execute("DROP TABLE cases")
    op.execute("DROP TABLE block_preview_snapshots")
    op.execute("DROP TABLE password_reset_tokens")
    op.execute("DROP TABLE sessions")
    op.execute("DROP TABLE user_notification_preferences")
    op.execute("DROP TABLE user_role_eligibility")
    op.execute("DROP TABLE user_roles")
    op.execute("DROP TABLE auth_login_attempts")
    op.execute("DROP TABLE background_jobs")
    op.execute("DROP TABLE assignment_decisions")
    op.execute("DROP TABLE task_correction_requests")
    op.execute("DROP TABLE task_finals")
    op.execute("DROP TABLE task_work_artifacts")
    op.execute("DROP TABLE tasks")
    op.execute("DROP TABLE study_blocks")
    op.execute("DROP TABLE users")
