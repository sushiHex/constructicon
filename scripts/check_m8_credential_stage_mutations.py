"""Post-reap credential publication mutations, exercised on credential-free Linux."""

from _mutations import run

MODULE = "constructicon.substrate.executors.credential_stage:"
PUBLISH = MODULE + "publish_credential"
CHECK = MODULE + "_checked"
T = "tests/substrate/test_credential_stage.py::"

MUTANTS = (
    ("1 regular source required", CHECK, "stat.S_ISREG(info.st_mode)", "True",
     T + "test_source_metadata_contract_rejects_each_invalid_field[kind]"),
    ("2 private source mode", CHECK, "stat.S_IMODE(info.st_mode) == 0o600", "True",
     T + "test_source_metadata_contract_rejects_each_invalid_field[mode]"),
    ("3 source owner", CHECK, "info.st_uid == owner_uid", "True",
     T + "test_source_metadata_contract_rejects_each_invalid_field[owner]"),
    ("4 source single link", CHECK, "info.st_nlink == 1", "True",
     T + "test_source_metadata_contract_rejects_each_invalid_field[links]"),
    ("5 nonempty source", CHECK, "0 < info.st_size <= MAX_CREDENTIAL_BYTES",
     "0 <= info.st_size <= MAX_CREDENTIAL_BYTES",
     T + "test_source_metadata_contract_rejects_each_invalid_field[empty]"),
    ("6 source nofollow", PUBLISH,
     "CREDENTIAL_FILE,\n            os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC,",
     "CREDENTIAL_FILE,\n            os.O_RDONLY | _O_NONBLOCK | _O_CLOEXEC,",
     T + "test_source_open_uses_nofollow_and_nonblocking_flags"),
    ("7 complete partial writes", PUBLISH, "remaining = remaining[written:]",
     "remaining = remaining[len(remaining):]",
     T + "test_partial_writes_are_completed_or_refused_without_publishing[False]"),
    ("8 zero write refuses", PUBLISH,
     'raise ContractViolation("the staged credential copy stopped")',
     "written = len(remaining)",
     T + "test_partial_writes_are_completed_or_refused_without_publishing[True]"),
    ("11 source metadata stays fixed", PUBLISH,
     "any(getattr(final, name) != getattr(initial, name) for name in unchanged_fields)",
     "False", T + "test_source_changes_during_copy_refuse_before_replacement[metadata]"),
    ("12 pre-replace sync", PUBLISH, "os.fsync(target)", "pass",
     T + "test_sync_failure_reports_whether_replacement_already_happened[False]"),
    ("13 directory sync", PUBLISH,
     "stage = CredentialFailureStage.DIRECTORY_SYNC\n        os.fsync(store_fd)",
     "stage = CredentialFailureStage.DIRECTORY_SYNC\n        pass",
     T + "test_sync_failure_reports_whether_replacement_already_happened[True]"),
    ("14 replaced failure classification", PUBLISH, "replaced = True", "replaced = False",
     T + "test_sync_failure_reports_whether_replacement_already_happened[True]"),
    ("15 unchanged file sync", PUBLISH, "os.fsync(old)", "pass",
     T + "test_unchanged_credential_is_synced_without_replacement[False]"),
    ("16 unchanged directory sync", PUBLISH,
     "stage = CredentialFailureStage.DIRECTORY_SYNC\n                os.fsync(store_fd)",
     "stage = CredentialFailureStage.DIRECTORY_SYNC\n                pass",
     T + "test_unchanged_credential_is_synced_without_replacement[True]"),
    ("17 bounded failure phase", PUBLISH, "stage = CredentialFailureStage.REPLACE",
     "stage = CredentialFailureStage.COPY",
     T + "test_publication_failure_stage_is_closed_path_free_and_preserves_durability[replace]"),
    ("18 cleanup preserves durable fact", PUBLISH,
     "replaced=replaced, stage=CredentialFailureStage.CLEANUP,\n"
     "                durable=durable, changed=changed,",
     "replaced=replaced, stage=CredentialFailureStage.CLEANUP,\n"
     "                durable=False, changed=changed,",
     T + "test_publication_failure_stage_is_closed_path_free_and_preserves_durability[cleanup]"),
    ("19 cleanup preserves unchanged fact", PUBLISH,
     "replaced=replaced, stage=CredentialFailureStage.CLEANUP,\n"
     "                durable=durable, changed=changed,",
     "replaced=replaced, stage=CredentialFailureStage.CLEANUP,\n"
     "                durable=durable, changed=None,",
     T + "test_publication_failure_stage_is_closed_path_free_and_preserves_durability[cleanup]"),
    ("20 failed cleanup never qualifies a lane",
     "constructicon.substrate.executors.codex_lane:launch_faults",
     'and launched.publication.get("failure_stage") is None', "and True",
     "tests/substrate/test_codex_lane.py::"
     "test_missing_or_nondurable_publication_never_qualifies_refresh[cleanup-failed]"),
)

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS))
