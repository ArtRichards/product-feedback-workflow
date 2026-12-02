# Google Gemini and Cloud Storage: engineer access guide

Project: `<GCP_PROJECT>`  
Project number: `<GCP_PROJECT_NUMBER>`

Use this guide to access the Gemini Developer API from a local development
machine. It does not configure Vertex AI, Google Drive, or Gmail access.
Commands use Bash and an installed Google Cloud CLI (`gcloud`); the optional
authentication check also needs Python 3. No application-specific repository
or scripts are required.

For Gemini API calls, complete sections 1–3. Add section 4 if the application
needs OAuth access to Google Cloud, and section 5 if Gemini must read private
Cloud Storage objects. An administrator can create a new application-specific
key using appendix A; do not assume another application's key is approved for
reuse.

Set these shell variables for the examples below:

```bash
export GCP_PROJECT="your-gcp-project-id"
export GCP_PROJECT_NUMBER="your-project-number"
```

## Which credential does what?

| Operation | Credential or permission |
|---|---|
| Retrieve an approved key or use `gcloud` | Your own account, authorized by `gcloud auth login` |
| Call the Gemini Developer API | Gemini API key supplied as `GEMINI_API_KEY` |
| Make OAuth calls from local application code | Application Default Credentials (ADC), authorized separately |
| Let Gemini read a private Cloud Storage object | Bucket read permission for the Gemini service agent, plus access for the calling OAuth identity |

These are separate: CLI login does not configure ADC, and ADC login does not
create a Gemini API key. An authorization API key is bound to a service account;
it is not a downloaded service-account private-key JSON file.[^adc][^key-types]

## 1. Sign in and confirm project access

Use your own administrator-approved Google account:

```bash
gcloud --version
gcloud auth login --project="$GCP_PROJECT"

gcloud projects describe "$GCP_PROJECT" \
  --format='value(projectId,projectNumber)'
```

The last command should identify your project and its numeric project number.
Commands below explicitly select this project; changing the global `gcloud`
project setting is unnecessary.

Ask the project administrator to confirm:

- Your account can access the project and use its approved APIs and quota.
- `apikeys.googleapis.com` and `generativelanguage.googleapis.com` are enabled.
- You have permission to retrieve the specific application-approved key.
- Billing, model availability, and quota meet the application's needs.

Key metadata requires `apikeys.keys.get`; retrieving the secret requires
`apikeys.keys.getKeyString`. Listing keys additionally requires
`apikeys.keys.list`. The predefined `roles/serviceusage.apiKeysViewer` role
includes secret retrieval—it is not a metadata-only role. Have the administrator
choose appropriate access; do not request project Owner or Editor just to read
a key.[^key-permissions]

## 2. Identify the approved Gemini key

In Google Cloud Console, select your project, then open
**APIs & Services → Credentials**. Ask the administrator which key belongs to
your application. If permitted, list non-secret metadata with:

```bash
gcloud services api-keys list \
  --project="$GCP_PROJECT" \
  --format='table(name,displayName,serviceAccountEmail)'
```

Set the approved key ID, not its secret value. The ID is the final component of
the resource `name`, not its display name:

```bash
APP_GEMINI_KEY_ID="REPLACE_WITH_APPROVED_KEY_ID"
APP_GEMINI_KEY_RESOURCE="projects/${GCP_PROJECT_NUMBER}/locations/global/keys/${APP_GEMINI_KEY_ID}"

gcloud services api-keys describe "$APP_GEMINI_KEY_RESOURCE" \
  --project="$GCP_PROJECT" \
  --format='yaml(name,displayName,serviceAccountEmail,restrictions.apiTargets)'
```

Confirm the API restriction is `generativelanguage.googleapis.com`. The
`serviceAccountEmail` field identifies an authorization key's bound service
account.[^key-schema]

For a new setup, use an authorization key. Google's guide announces rejection
of standard Gemini keys during September 2026, without specifying an exact
day. If the approved key has no service-account binding, ask the administrator
to provision a new authorization key rather than relying on the old key's
continued acceptance. Google AI Studio creates authorization keys by default;
appendix A gives the CLI alternative.[^key-types]

## 3. Retrieve the secret safely and run your application

Define this function in the same Bash session as `APP_GEMINI_KEY_RESOURCE`.
It captures the key without printing it, and supplies it only to the function's
subshell and the program launched from it. It does not write the secret to a
file or add it to the parent shell's environment.[^get-key]

```bash
with_gemini_key() (
  set +x
  set -euo pipefail

  if (($# == 0)); then
    printf '%s\n' 'Usage: with_gemini_key COMMAND [ARGS...]' >&2
    exit 2
  fi
  if [[ "${APP_GEMINI_KEY_RESOURCE:-}" != projects/"${GCP_PROJECT_NUMBER}"/locations/global/keys/* ]]; then
    printf '%s\n' 'Set APP_GEMINI_KEY_RESOURCE to the approved key in this project.' >&2
    exit 2
  fi

  if ! app_gemini_key_value="$(CLOUDSDK_CORE_LOG_HTTP=false \
    CLOUDSDK_CORE_DISABLE_FILE_LOGGING=true \
    gcloud services api-keys get-key-string \
    "$APP_GEMINI_KEY_RESOURCE" \
    --project="$GCP_PROJECT" \
    --format='value(keyString)' --verbosity=error --quiet 2>/dev/null)"; then
    printf '%s\n' 'Key retrieval failed. Check CLI login and key access; credential output suppressed.' >&2
    exit 1
  fi
  if [[ -z "$app_gemini_key_value" || "$app_gemini_key_value" == *$'\n'* || "$app_gemini_key_value" == *$'\r'* ]]; then
    printf '%s\n' 'Key retrieval did not return a single nonempty value.' >&2
    exit 1
  fi

  unset GOOGLE_API_KEY
  export GEMINI_API_KEY="$app_gemini_key_value"
  "$@"
)
```

Launch your own application, for example:

```bash
with_gemini_key python3 app.py
```

Your program must read `GEMINI_API_KEY` or use a Gemini client library that
does so. `GOOGLE_API_KEY` is deliberately unset in the child because it takes
precedence in Google's SDK when both variables are set.[^key-types]

The retrieval subprocess disables `gcloud` HTTP/file logging, including
inherited logging settings.[^logging] The wrapper does not filter your program's
output. Do not launch `env` or `printenv` through it, log request headers, or
enable debugging that exposes credentials. Treat the child process's environment
as sensitive. Never paste the key into chat, source code, shell startup files,
or command-line arguments.

### Optional authentication check

This uses Python's standard library to call the models-list endpoint. It rejects
redirects so the key cannot be forwarded to another host. It does not submit a
generation request or upload any application data.[^models]

```bash
with_gemini_key python3 - <<'PY'
import os
import sys
import urllib.error
import urllib.request

class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

opener = urllib.request.build_opener(NoRedirects())
request = urllib.request.Request(
    "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
)
try:
    with opener.open(request, timeout=30):
        pass
except urllib.error.HTTPError as error:
    print(f"Gemini check failed: HTTP {error.code}; response omitted.", file=sys.stderr)
    sys.exit(1)
except Exception:
    print("Gemini check failed; check network and local configuration.", file=sys.stderr)
    sys.exit(1)
print("Gemini models-list authentication succeeded.")
PY
```

Success verifies only this API operation. Separately test your selected model,
generation quota, and any file-access workflow before relying on the setup.

## 4. Authorize local application code with OAuth ADC, when needed

Skip this section if the application only needs Gemini API-key calls.
For Cloud Storage file registration, authorize both of these scopes:

```bash
gcloud auth application-default login \
  --project="$GCP_PROJECT" \
  --billing-project="$GCP_PROJECT" \
  --scopes=https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/devstorage.read_only

gcloud auth application-default set-quota-project "$GCP_PROJECT"
```

Complete the browser consent yourself, using the account approved for the
application. These commands replace the machine user's existing local ADC
configuration; check whether other local applications depend on it first.
The ADC identity needs `serviceusage.services.use` on the project (for example,
through `roles/serviceusage.serviceUsageConsumer`). The explicit quota-project
step also prevents an unrelated existing quota setting from being used.[^adc][^quota]

On Linux/macOS, the usual ADC file is
`$HOME/.config/gcloud/application_default_credentials.json`; on Windows it is
`%APPDATA%\gcloud\application_default_credentials.json`. This contains sensitive
OAuth credentials, not the Gemini key. Do not print or share it. An existing
`GOOGLE_APPLICATION_CREDENTIALS` setting can override these local credentials;
remove that override only if your application should use this login.[^adc-location]

For a headless machine, add `--no-browser` to the login command and follow its
remote-bootstrap instructions on a trusted machine with both `gcloud` and a
browser. If organizational policy requires a custom OAuth client, add
`--client-id-file=/path/to/approved-desktop-oauth-client.json` and run the
quota-project command afterward. That file is an OAuth client configuration,
not a service-account key or the generated ADC file. Do not combine the custom
client option with `--no-launch-browser`, or bypass an organization's consent
restrictions.[^adc]

Check token refresh without displaying the token:

```bash
(
  set +x
  if CLOUDSDK_CORE_LOG_HTTP=false CLOUDSDK_CORE_DISABLE_FILE_LOGGING=true \
    gcloud auth application-default print-access-token \
    --verbosity=error >/dev/null 2>&1; then
    printf '%s\n' 'ADC token refresh succeeded.'
  else
    printf '%s\n' 'ADC refresh failed; repeat the approved login flow.' >&2
    exit 1
  fi
)
```

This checks refresh, not granted scopes or bucket access. For GCS registration,
the application must use OAuth with both scopes and select the intended quota
project. Direct REST registration uses `x-goog-user-project` for that project.
Use a separate API-key client for Gemini generation; do not accidentally send
both credentials on the registration request. An OAuth scope does not grant
missing IAM permissions, and `cloud-platform` is not a read-only scope.[^gcs]

## 5. Private Cloud Storage access, only if the application needs it

Use the application's approved bucket, not an unrelated application's bucket.
The administrator must grant access to two distinct identities:

1. The calling OAuth/ADC identity needs read access to the intended source
   objects. Uploading new objects requires separately approved write access.
2. The Google-managed Gemini service agent needs `roles/storage.objectViewer`
   on the intended bucket so Gemini can read the registered objects.[^gcs]

The Gemini service agent for your project normally has this form:

```text
service-${GCP_PROJECT_NUMBER}@gcp-sa-generativelanguage.iam.gserviceaccount.com
```

If not already configured, an authorized administrator can run:

```bash
gcloud services enable generativelanguage.googleapis.com storage.googleapis.com \
  --project="$GCP_PROJECT"

gcloud beta services identity create \
  --service=generativelanguage.googleapis.com \
  --project="$GCP_PROJECT"

APP_GCS_BUCKET="REPLACE_WITH_APPROVED_BUCKET_NAME"
GEMINI_SERVICE_AGENT="service-${GCP_PROJECT_NUMBER}@gcp-sa-generativelanguage.iam.gserviceaccount.com"

gcloud storage buckets add-iam-policy-binding "gs://${APP_GCS_BUCKET}" \
  --project="$GCP_PROJECT" \
  --member="serviceAccount:${GEMINI_SERVICE_AGENT}" \
  --role=roles/storage.objectViewer
```

These commands change project services/IAM; they are administrator setup, not
normal application startup. Confirm the returned service identity before the
grant. Keep the bucket private and grant access only on the intended bucket.
The caller's own bucket permission must be configured separately.

This Google-managed service agent is **not** the account bound to the Gemini
authorization key in appendix A. Do not give the key-bound account storage
permissions merely to make file registration work.

## Appendix A. Administrator: create a new application-specific authorization key

Skip this appendix if an approved authorization key is already available.
Creating keys, enabling APIs, and creating service accounts require explicit
administrator approval. These instructions do not rotate, rename, or revoke
existing keys.

The provisioning operator needs API-key creation/service-usage access plus
permission to bind the service account. Google's documented roles are
`roles/serviceusage.apiKeysAdmin`, `roles/serviceusage.serviceUsageViewer`,
`roles/iam.serviceAccountUser`, and
`roles/iam.serviceAccountApiKeyBindingAdmin`. Creating the account and enabling
APIs additionally require `iam.serviceAccounts.create` and
`serviceusage.services.enable`. An administrator should choose least-privilege
grants or perform the provisioning themselves.[^create]

For Gemini, use a dedicated key-bound service account with **no IAM roles**.
The operator's provisioning permissions are not roles to assign to that account.
Google specifically recommends this arrangement for Gemini authorization keys.
Do not create or download a JSON private key for the account.[^key-security]

Replace the sample IDs with unused names for your application. Run once:

```bash
APP_GEMINI_SA_ID="myapp-gemini"
APP_GEMINI_KEY_ID="myapp-gemini-20260101"
APP_GEMINI_KEY_RESOURCE="projects/${GCP_PROJECT_NUMBER}/locations/global/keys/${APP_GEMINI_KEY_ID}"

(
  set +x
  set -euo pipefail

  gcloud services enable \
    apikeys.googleapis.com generativelanguage.googleapis.com iam.googleapis.com \
    --project="$GCP_PROJECT"

  gcloud iam service-accounts create "$APP_GEMINI_SA_ID" \
    --project="$GCP_PROJECT" \
    --display-name="Application Gemini identity"

  # Creation can emit the secret, including in progress output.
  # Suppress both output streams; show only selected metadata afterward.
  if ! CLOUDSDK_CORE_LOG_HTTP=false CLOUDSDK_CORE_DISABLE_FILE_LOGGING=true \
    gcloud beta services api-keys create \
    --project="$GCP_PROJECT" \
    --key-id="$APP_GEMINI_KEY_ID" \
    --display-name="Application Gemini key" \
    --api-target=service=generativelanguage.googleapis.com \
    --service-account="${APP_GEMINI_SA_ID}@${GCP_PROJECT}.iam.gserviceaccount.com" \
    --verbosity=error --quiet >/dev/null 2>&1; then
    printf '%s\n' 'Key creation did not report success. Check metadata and administrator access before retrying; credential output suppressed.' >&2
    exit 1
  fi

  gcloud services api-keys describe "$APP_GEMINI_KEY_RESOURCE" \
    --project="$GCP_PROJECT" \
    --format='yaml(name,displayName,serviceAccountEmail,restrictions.apiTargets)'
)
```

Confirm the expected `serviceAccountEmail` and Gemini-only restriction in the
metadata, then return to section 3. Share the resource identifier with authorized
engineers, not the secret. If provisioning fails partway through, inspect the
named resources before retrying; an earlier step may already have succeeded.
The default organization-policy prohibition on authorization keys has an
exception for keys restricted solely to the Gemini API; do not disable an
organization-wide policy as a routine setup step.[^create]

## Troubleshooting and handling rules

| Symptom | Check |
|---|---|
| Key retrieval fails | Repeat `gcloud auth login` if required; verify the resource ID and `apikeys.keys.getKeyString` permission. |
| Gemini rejects the key | Check Gemini-only restrictions, authorization-key binding, API enablement, and whether the key is blocked or revoked. |
| CLI works but application OAuth fails | CLI login and ADC are separate; inspect intentional credential overrides and repeat ADC consent if required. |
| Quota-project permission denied | Ask for `serviceusage.services.use` on the project, then set the ADC quota project again. |
| GCS registration denied | Check both OAuth scopes, the ADC principal's source-object access, and the Gemini service agent's bucket role. |

Never use a bare `get-key-string` or `print-access-token` command in a recorded
terminal, and never enable `--log-http` around credentials. Do not distribute
user ADC files or service-account private keys. For deployment, arrange an
approved secret-delivery and workload-identity setup with the administrator;
this local browser-login procedure is not a deployment credential strategy.

## Official references

[^key-types]: Gemini API key types, migration, and environment variables: `https://ai.google.dev/gemini-api/docs/api-key`
[^key-permissions]: API Keys IAM permissions: `https://docs.cloud.google.com/api-keys/docs/access-control`
[^key-schema]: API key metadata, including `serviceAccountEmail`: `https://docs.cloud.google.com/api-keys/docs/reference/rest/v2/projects.locations.keys`
[^get-key]: Retrieve an API key string: `https://docs.cloud.google.com/sdk/gcloud/reference/services/api-keys/get-key-string`
[^logging]: Google Cloud CLI logging configuration: `https://docs.cloud.google.com/sdk/gcloud/reference/config/set`
[^models]: Gemini models-list API: `https://ai.google.dev/api/models#method:-models.list`
[^adc]: Local ADC login, scopes, and remote-browser options: `https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login`
[^quota]: Set the ADC quota project: `https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/set-quota-project`
[^adc-location]: ADC discovery order and credential locations: `https://docs.cloud.google.com/docs/authentication/application-default-credentials`
[^gcs]: Register Google Cloud Storage files: `https://ai.google.dev/gemini-api/docs/file-input-methods#register-google-cloud-storage-files`
[^create]: Create and bind API keys: `https://docs.cloud.google.com/docs/authentication/api-keys`
[^key-security]: Gemini authorization-key security guidance: `https://docs.cloud.google.com/docs/authentication/api-keys-best-practices`
