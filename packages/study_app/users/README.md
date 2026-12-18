# Study App User Seeds

This directory holds TOML templates for creating or updating study app users.
Real user files can contain temporary passwords and must stay out of git.

Copy `example.toml` to `dev.toml`. Generate a different password for each account.
Keep this file private. Set `STUDY_APP_USERS_FILE=./users/dev.toml` to select it.

Supported fields for each `[[users]]` entry:

- `username`
- `email`
- `password`
- `display_name`
- `roles`
- `active_secondary_review_pool`
- `force_password_reset`

For existing users, seeding preserves changed passwords by default. If the
current password no longer matches the configured temporary password, the seeder
updates profile fields, roles, active status, and eligibility without replacing
the password hash or changing `force_password_reset`. If the existing user is
still using the configured temporary password, the seeder may refresh that
temporary password hash and apply the configured `force_password_reset` value.
New users are created with the configured password and reset flag.
