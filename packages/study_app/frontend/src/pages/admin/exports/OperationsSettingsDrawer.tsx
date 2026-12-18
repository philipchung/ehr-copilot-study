import { AdminDrawerSection, AdminSideDrawer } from "../../../components/admin/AdminChrome";
import { HelpTip } from "../../../components/HelpTip";
import {
  ActionButton,
  FieldLabel,
        type ValidationFeedback,
        ValidationSummary,
} from "../../../components/common/PageScaffold";
import type { RuntimeSettingsResponse } from "../../../api/admin";
import type {
  OperationsSettingsDraft,
  OperationsSettingsFieldErrors,
} from "../runtimeSettingsHelpers";

function fieldClassName(hasError: boolean, ...classNames: string[]) {
  return [...classNames, hasError ? "field-invalid" : ""].filter(Boolean).join(" ");
}

function OperationsSettingsCheckboxRow(props: {
  checked: boolean;
  help: string;
  label: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="user-setting-row operations-settings-checkbox-row">
      <input type="checkbox" checked={props.checked} onChange={(event) => props.onChange(event.target.checked)} />
      <span className="inline-help operations-settings-checkbox-copy">
        <span>{props.label}</span>
        <HelpTip text={props.help} label={`${props.label} help`} />
      </span>
    </label>
  );
}

export function OperationsSettingsDrawer(props: {
  hasUnsavedSettingsChanges: boolean;
  isSettingsSavePending: boolean;
  isDrawerOpen: boolean;
  onSaveSettings: () => void;
  onTestWriteAccess: (target: "primary" | "secondary" | "backup" | "secondaryBackup") => void;
  pathTestResults: {
    primary: string | null;
    secondary: string | null;
    backup: string | null;
    secondaryBackup: string | null;
  };
  settingsFieldErrors: OperationsSettingsFieldErrors;
  settingsSource: RuntimeSettingsResponse["settings"];
  settingsSaveError: string | null;
  settingsValidationMessages: string[];
  setIsDrawerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setSettingsForm: (next: OperationsSettingsDraft) => void;
  settingsForm: OperationsSettingsDraft;
}) {
  const { settingsForm, settingsSource, setSettingsForm } = props;
  const hasSecondaryPath = Boolean(
    (settingsForm.secondary_export_dir || settingsSource.effective_secondary_export_dir || "").trim(),
  );
  const hasSecondaryBackupPath = Boolean(
    (settingsForm.secondary_backup_dir || settingsSource.effective_secondary_backup_dir || "").trim(),
  );
  const validationFeedback: ValidationFeedback | undefined =
    props.settingsValidationMessages.length > 0 || props.settingsSaveError
      ? {
          sectionKeys: [],
          controlKeys: [],
          items: Array.from(
            new Set(
              [props.settingsSaveError, ...props.settingsValidationMessages].filter(
                (message): message is string => Boolean(message),
              ),
            ),
          ),
          message: null,
        }
      : undefined;
  const saveStatusLabel = props.isSettingsSavePending
    ? "Saving changes..."
    : props.settingsSaveError
      ? "Autosave failed. Review the message below or retry."
    : props.hasUnsavedSettingsChanges
      ? "Unsaved changes pending."
      : "Changes save automatically.";

  return (
    <AdminSideDrawer
      title="Operations Settings"
      handleLabel="Settings"
      panelClassName="operations-settings-drawer-panel"
      open={props.isDrawerOpen}
      onToggle={() => props.setIsDrawerOpen((current) => !current)}
    >
      <div className="field-stack operations-settings-drawer">
        <ValidationSummary feedback={validationFeedback} />
        <AdminDrawerSection
          title="Scheduler settings"
          description="Configure automated study operations and their run cadence."
        >
          <div className="field-stack operations-settings-toggle-list">
            <OperationsSettingsCheckboxRow
              checked={settingsForm.scheduler_enabled}
              help="Master switch for automated background study operations. Turn this off only if you want all scheduled jobs paused."
              label="Scheduler enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, scheduler_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.auto_overdue_scan_enabled}
              help="Automatically checks for tasks that have crossed the configured overdue warning or escalation thresholds."
              label="Auto overdue scan"
              onChange={(checked) => setSettingsForm({ ...settingsForm, auto_overdue_scan_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.auto_nightly_exports_enabled}
              help="Automatically generates archival and analysis exports on the nightly schedule."
              label="Auto nightly exports"
              onChange={(checked) =>
                setSettingsForm({ ...settingsForm, auto_nightly_exports_enabled: checked })
              }
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.auto_pg_dump_enabled}
              help="Automatically creates a database backup dump on the nightly schedule."
              label="Auto pg_dump backup"
              onChange={(checked) => setSettingsForm({ ...settingsForm, auto_pg_dump_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.auto_rater_status_emails_enabled}
              help="Queues one weekly status email for each opted-in rater after assignments are published."
              label="Auto rater status emails"
              onChange={(checked) =>
                setSettingsForm({ ...settingsForm, auto_rater_status_emails_enabled: checked })
              }
            />
          </div>
          <label
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.overdue_scan_interval_minutes),
              "field-stack",
              "operations-settings-field",
            )}
          >
            <FieldLabel
              label="Overdue scan cadence (minutes)"
              help="How often the worker should scan for tasks that have reached the warning or escalation thresholds."
            />
            <input
              aria-label="Overdue scan cadence (minutes)"
              className={fieldClassName(
                Boolean(props.settingsFieldErrors.overdue_scan_interval_minutes),
              )}
              type="number"
              min={5}
              value={settingsForm.overdue_scan_interval_minutes}
              onChange={(event) =>
                setSettingsForm({
                  ...settingsForm,
                  overdue_scan_interval_minutes: event.target.value,
                })
              }
            />
            {props.settingsFieldErrors.overdue_scan_interval_minutes ? (
              <div className="field-error">
                {props.settingsFieldErrors.overdue_scan_interval_minutes}
              </div>
            ) : null}
          </label>
          <label
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.nightly_exports_time_local),
              "field-stack",
              "operations-settings-field",
            )}
          >
            <FieldLabel
              label="Nightly export time"
              help="Local server time when nightly exports should be generated."
            />
            <input
              aria-label="Nightly export time"
              className={fieldClassName(
                Boolean(props.settingsFieldErrors.nightly_exports_time_local),
              )}
              value={settingsForm.nightly_exports_time_local}
              onChange={(event) =>
                setSettingsForm({ ...settingsForm, nightly_exports_time_local: event.target.value })
              }
            />
            {props.settingsFieldErrors.nightly_exports_time_local ? (
              <div className="field-error">
                {props.settingsFieldErrors.nightly_exports_time_local}
              </div>
            ) : null}
          </label>
          <label
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.nightly_pg_dump_time_local),
              "field-stack",
              "operations-settings-field",
            )}
          >
            <FieldLabel
              label="Nightly pg_dump time"
              help="Local server time when database backup should run."
            />
            <input
              aria-label="Nightly pg_dump time"
              className={fieldClassName(
                Boolean(props.settingsFieldErrors.nightly_pg_dump_time_local),
              )}
              value={settingsForm.nightly_pg_dump_time_local}
              onChange={(event) =>
                setSettingsForm({ ...settingsForm, nightly_pg_dump_time_local: event.target.value })
              }
            />
            {props.settingsFieldErrors.nightly_pg_dump_time_local ? (
              <div className="field-error">
                {props.settingsFieldErrors.nightly_pg_dump_time_local}
              </div>
            ) : null}
          </label>
        </AdminDrawerSection>
        <AdminDrawerSection
          title="Export & backup settings"
          description="Configure the artifact destinations and which export formats are enabled."
        >
          <div
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.primary_export_dir),
              "field-stack",
              "operations-settings-path-group",
            )}
          >
            <FieldLabel
              label="Primary export directory"
              help="Optional override for the main filesystem directory where export artifacts will be written. Leave blank to use the app default."
            />
            <div className="operations-settings-input-row">
              <input
                aria-label="Primary export directory"
                className={fieldClassName(Boolean(props.settingsFieldErrors.primary_export_dir))}
                placeholder={settingsSource.effective_primary_export_dir}
                value={settingsForm.primary_export_dir}
                onChange={(event) =>
                  setSettingsForm({ ...settingsForm, primary_export_dir: event.target.value })
                }
              />
              <ActionButton
                label="Test path"
                help="Checks whether the server can create files in the effective primary export directory."
                onClick={() => props.onTestWriteAccess("primary")}
                variant="outline"
                size="dense"
              />
            </div>
            <div className="panel-context-label operations-settings-meta">
              Effective path: {settingsSource.effective_primary_export_dir}
            </div>
            {props.settingsFieldErrors.primary_export_dir ? (
              <div className="field-error">{props.settingsFieldErrors.primary_export_dir}</div>
            ) : null}
            {props.pathTestResults.primary ? (
              <div className="panel-context-label operations-settings-meta">
                {props.pathTestResults.primary}
              </div>
            ) : null}
          </div>
          <div
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.secondary_export_dir),
              "field-stack",
              "operations-settings-path-group",
            )}
          >
            <FieldLabel
              label="Secondary export directory"
              help="Optional second location to copy export artifacts, such as a NAS mount or sync folder."
            />
            <div className="operations-settings-input-row">
              <input
                aria-label="Secondary export directory"
                className={fieldClassName(Boolean(props.settingsFieldErrors.secondary_export_dir))}
                placeholder={settingsSource.effective_secondary_export_dir ?? ""}
                value={settingsForm.secondary_export_dir}
                onChange={(event) =>
                  setSettingsForm({
                    ...settingsForm,
                    secondary_export_dir: event.target.value,
                  })
                }
              />
              <ActionButton
                label="Test path"
                help="Checks whether the server can create files in the effective secondary export directory."
                onClick={() => props.onTestWriteAccess("secondary")}
                disabled={!hasSecondaryPath}
                variant="outline"
                size="dense"
              />
            </div>
            <div className="panel-context-label operations-settings-meta">
              Effective path: {settingsSource.effective_secondary_export_dir ?? "Not configured"}
            </div>
            {props.settingsFieldErrors.secondary_export_dir ? (
              <div className="field-error">{props.settingsFieldErrors.secondary_export_dir}</div>
            ) : null}
            {props.pathTestResults.secondary ? (
              <div className="panel-context-label operations-settings-meta">
                {props.pathTestResults.secondary}
              </div>
            ) : null}
          </div>
          <div
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.backup_dir),
              "field-stack",
              "operations-settings-path-group",
            )}
          >
            <FieldLabel
              label="Backup directory"
              help="Optional override for the filesystem directory used for backup copies such as pg_dump output. Leave blank to use the app default."
            />
            <div className="operations-settings-input-row">
              <input
                aria-label="Backup directory"
                className={fieldClassName(Boolean(props.settingsFieldErrors.backup_dir))}
                placeholder={settingsSource.effective_backup_dir}
                value={settingsForm.backup_dir}
                onChange={(event) => setSettingsForm({ ...settingsForm, backup_dir: event.target.value })}
              />
              <ActionButton
                label="Test path"
                help="Checks whether the server can create files in the effective backup directory."
                onClick={() => props.onTestWriteAccess("backup")}
                variant="outline"
                size="dense"
              />
            </div>
            <div className="panel-context-label operations-settings-meta">
              Effective path: {settingsSource.effective_backup_dir}
            </div>
            {props.settingsFieldErrors.backup_dir ? (
              <div className="field-error">{props.settingsFieldErrors.backup_dir}</div>
            ) : null}
            {props.pathTestResults.backup ? (
              <div className="panel-context-label operations-settings-meta">
                {props.pathTestResults.backup}
              </div>
            ) : null}
          </div>
          <div
            className={fieldClassName(
              Boolean(props.settingsFieldErrors.secondary_backup_dir),
              "field-stack",
              "operations-settings-path-group",
            )}
          >
            <FieldLabel
              label="Secondary backup directory"
              help="Optional second location to copy backup artifacts such as pg_dump output."
            />
            <div className="operations-settings-input-row">
              <input
                aria-label="Secondary backup directory"
                className={fieldClassName(Boolean(props.settingsFieldErrors.secondary_backup_dir))}
                placeholder={settingsSource.effective_secondary_backup_dir ?? ""}
                value={settingsForm.secondary_backup_dir}
                onChange={(event) =>
                  setSettingsForm({
                    ...settingsForm,
                    secondary_backup_dir: event.target.value,
                  })
                }
              />
              <ActionButton
                label="Test path"
                help="Checks whether the server can create files in the effective secondary backup directory."
                onClick={() => props.onTestWriteAccess("secondaryBackup")}
                disabled={!hasSecondaryBackupPath}
                variant="outline"
                size="dense"
              />
            </div>
            <div className="panel-context-label operations-settings-meta">
              Effective path: {settingsSource.effective_secondary_backup_dir ?? "Not configured"}
            </div>
            {props.settingsFieldErrors.secondary_backup_dir ? (
              <div className="field-error">{props.settingsFieldErrors.secondary_backup_dir}</div>
            ) : null}
            {props.pathTestResults.secondaryBackup ? (
              <div className="panel-context-label operations-settings-meta">
                {props.pathTestResults.secondaryBackup}
              </div>
            ) : null}
          </div>
          <div className="field-stack operations-settings-toggle-list">
            <OperationsSettingsCheckboxRow
              checked={settingsForm.json_export_enabled}
              help="Write the JSON archive artifact during export runs."
              label="JSON export enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, json_export_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.jsonl_export_enabled}
              help="Write the JSONL archive artifact during export runs."
              label="JSONL export enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, jsonl_export_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.csv_export_enabled}
              help="Write the CSV analysis dataset during export runs."
              label="CSV export enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, csv_export_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.parquet_export_enabled}
              help="Write the Parquet analysis dataset during export runs."
              label="Parquet export enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, parquet_export_enabled: checked })}
            />
            <OperationsSettingsCheckboxRow
              checked={settingsForm.pg_dump_enabled}
              help="Allow pg_dump database backups to run using the configured backup directory."
              label="pg_dump enabled"
              onChange={(checked) => setSettingsForm({ ...settingsForm, pg_dump_enabled: checked })}
            />
          </div>
          <div className="operations-settings-save-status-row">
            <div className="operations-settings-save-status panel-context-label">
              {saveStatusLabel}
            </div>
            {props.settingsSaveError &&
            props.hasUnsavedSettingsChanges &&
            !props.isSettingsSavePending ? (
              <ActionButton
                label="Retry save"
                help="Retry persisting the current operations settings after a failed autosave."
                onClick={props.onSaveSettings}
                size="dense"
                variant="outline"
              />
            ) : null}
          </div>
        </AdminDrawerSection>
      </div>
    </AdminSideDrawer>
  );
}
