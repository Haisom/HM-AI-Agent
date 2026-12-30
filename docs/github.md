# GitHub Apps in hAIsom

Use the interactive session to review a repository and approve individual
changes. Use a separate read-only installation for unattended jobs. Both
are optional, work without a model and require `--online` before `--github`.
No personal access token, browser cookies, Git credential helper, Codex
account or external AI service is used. This client targets GitHub.com.

## Choose an app

Use your own registration. These [prefilled forms](https://docs.github.com/en/apps/sharing-github-apps/registering-a-github-app-using-url-parameters)
open GitHub's settings for a personal account. Review the permissions
before creating anything. For an organization, use its developer
settings and follow the [registration guide](https://docs.github.com/en/apps/creating-github-apps/setting-up-a-github-app/registering-a-github-app).

| Use | GitHub App settings |
|---|---|
| [Interactive app](https://github.com/settings/apps/new?url=https%3A%2F%2Fgithub.com%2FHaisom%2FhAIsom-Agent&public=false&webhook_active=false&contents=write&issues=write&pull_requests=write&checks=read) | Enable **Device flow** manually. Keep user token expiration enabled. No key file is needed. |
| [Unattended app](https://github.com/settings/apps/new?url=https%3A%2F%2Fgithub.com%2FHaisom%2FhAIsom-Agent&public=false&webhook_active=false&contents=read&issues=read&pull_requests=read&checks=read) | Keep device flow off. Grant read permissions only. Generate its private key after registration. |

Give each a unique name. Leave webhooks off and choose **Only on this account**
where available. Under **Install App**, select **Only select repositories**
and start with a disposable repository. Avoid granting access to unrelated
repositories. For both modes the repository permissions depend on the
commands you use.

| Commands | Read permission | Additional permission to write |
|---|---|---|
| `repo` | Metadata | None |
| `issues`, `issue NUMBER` | Issues | Issues write for `comment` |
| `pulls`, `pull NUMBER` | Pull requests | Pull requests write for `pr` |
| `commits` | Contents | Contents write for `branch` |
| `checks REF` | Checks | None |

Remove unused permissions. No administration, Actions write or workflow
write permission is needed. Use a separate read-only app for jobs because
possession of a private key gives access to that app's full authority.

## Sign in interactively

Copy the **Client ID** from the interactive app's settings. It is public
and usually starts with `Iv`. Do not use the numeric App ID, a client
secret or an access token. In a standard PowerShell window run the following
from the checkout, replacing `OWNER/REPO` with your installed repository.

```powershell
$env:HAISOM_GITHUB_CLIENT_ID = Read-Host "Interactive GitHub App client ID"
python main.py --online --github OWNER/REPO
```

1. Verify the repository. Type the displayed one-time approval phrase.
2. Visit [GitHub device login](https://github.com/login/device) yourself.
   Enter only the code from the local command you just started. Verify
   the app name and permissions on GitHub. Keep the code out of chat.
3. Check the account and repository printed in your terminal. Enter one
   command per line at `GitHub>`. Use `exit` to end the process.

```text
repo
issues
issue 12
pulls
pull 34
commits
checks main
help
```

Lists show the first five results. GitHub includes pull requests in its
issues feed, so `issues` labels both kinds. Checks show up to 20 runs.
The client returns a subset of fields, clips long values to 600 characters
and cites the GitHub source. Treat all repository text as untrusted.
Nothing is submitted to a model or parsed as a second command.

### Approving a change

Each of these commands previews the acting user, endpoint and exact JSON
before sending anything. Type the fresh phrase to approve that one write.
Press Enter to cancel. Piped input and redirected output cannot approve.
Examples below use placeholders. They can change a real repository if
approved.

```text
branch feature/demo FULL_40_CHARACTER_COMMIT_SHA
comment 12 I reproduced this with the documented test.
pr feature/demo main Add the tested change
```

`branch` creates a remote branch pointing at an existing commit. It
leaves your working tree alone. Use `commits` to find a full SHA.
`comment` posts a single-line issue or pull request comment.
`pr` opens a same-repository pull request from the first branch into
the second. The head needs commits ahead of the base. This client
does not push local files, merge, force-update or delete branches.
GitHub rules still apply. Writes may trigger notifications or workflows.
If the outcome is uncertain, inspect GitHub before retrying. The client
never retries a write automatically.

## Run a read-only job

Use OpenSSL 3 on PATH and a trusted checkout writable only by the intended
user. In a normal PowerShell window, prepare the local key directory once.

```powershell
python main.py --github init
```

This local step creates a restricted directory. Skip it if you already
prepared the directory on this PC. Copy the unattended
app's [private key](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)
there as `app.pem`. Its expected checkout path is `.local/github/app.pem`.
On Windows check the copied file's Security tab. The owner, system
and administrators may have access. Keep other users out. Protect any
remaining download or backup copies too.
Keep the key private and out of source control, shared drives, shell
arguments, prompts and logs. On Unix set the key's permissions to 600.
No key is supplied with the project.

```powershell
$env:HAISOM_GITHUB_JOB_CLIENT_ID = Read-Host "Read-only GitHub App client ID"
$env:HAISOM_GITHUB_JOB_REPO = "OWNER/REPO"
python main.py --online --github OWNER/REPO --read checks main
python main.py --online --github OWNER/REPO --read commits
```

For automation, set these two public configuration values in the job's
environment. Use the same standard account and the exact configured
repository spelling. Each invocation runs one read command and exits.
Success produces a JSON object on stdout with `repository`, `action`,
`source`, `retrieved` and `result`. Errors go to stderr with a nonzero
exit code. Keep redirected private reports local. No scheduler or
background service is installed.

The job signs a short-lived [app JWT](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/obtaining-a-json-web-token-jwt-for-a-github-app)
using OpenSSL, looks up the repository's installation and requests an
[installation access token](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)
limited to that repository and read permission for the selected operation.
Unattended writes are rejected before signing or making a request.

### Local profiles

Instead of setting public configuration values for each terminal, you can
keep them in the protected GitHub directory. Environment settings take
precedence. Put only public client IDs and the intended repository scope
in these JSON files. The private key stays in the separate `app.pem`.

| File | Example |
|---|---|
| `.local/github/interactive.json` | `{"CLIENT_ID":"YOUR_INTERACTIVE_CLIENT_ID"}` |
| `.local/github/job.json` | `{"JOB_CLIENT_ID":"YOUR_JOB_CLIENT_ID","JOB_REPO":"OWNER/REPO"}` |

For deliberate owner-wide access, `OWNER/*` allows separate jobs against
repositories belonging to that owner. Each job still requests one named
repository. The app installation and GitHub permissions determine what
is accessible. Installing on all repositories includes future repositories
under that account. Other owners' repositories require their own installation.

## Troubleshooting and revocation

- Interactive login uses GitHub's [device flow](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app#using-the-device-flow-to-generate-a-user-access-token).
  Check the client ID and device flow setting. After denial or expiration,
  start a fresh session. hAIsom stores no access or refresh tokens on disk.
  Exiting drops the local session. To revoke access on GitHub, remove the
  authorization under **Settings → Applications → Authorized GitHub Apps**.
- Check the selected installation, account, repository, app permissions
  and branch rules for 403 or 404 errors. For installation failures,
  also check the PC clock and that the client ID matches the private key.
  Rotate a lost key immediately in the app's settings. Suspend or uninstall
  the app if needed. Deleting a local file alone cannot revoke a key.
- HTTPS requests use a 15-second deadline per exchange and a 1 MiB JSON
  response limit. Redirects, cookies and proxy settings are disabled.
  A slow or oversized response fails without a retry.

## Local verification

```powershell
python -S -B -m unittest discover -s tests -p test_github.py
```

The [tests](../tests/test_github.py) use synthetic accounts and temporary
keys. The local TLS fixture exercises sign-in, approved branch and pull
request creation, and a read-only installation job without touching a
real GitHub repository. OpenSSL 3 enables the signing and HTTPS tests.
Live use requires your own installed app and account authorization.
