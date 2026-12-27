# Connect GitHub

Discover works without an account. An optional sign-in gives faster refreshes and reads public data only.

**Connect GitHub** appears only when the build has a GitHub client ID.

## Sign in

1. In **Discover**, open the **GitHub** tab or the settings menu.
2. Select **Connect GitHub**.
3. Select **Copy**, then **Open GitHub**.
4. Enter the code on `github.com` and approve. Never enter it anywhere else.

Studio shows your username when it is done. **Import my stars** adds your public stars; nothing is imported until you select it.

## Privacy and security

| Question | Answer |
| --- | --- |
| What can it read? | Public data. Studio requests no scopes and changes nothing on your account |
| What does Studio ask for? | Never a password, personal access token or client secret |
| Where is the login kept? | In your system's password store. Without one, it lasts until Studio closes |
| Where is it sent? | Only to `api.github.com`, and to `github.com` to sign in or renew |
| Is it in exports, logs or the Discover database? | No |

Production and Testing share the login.

## Disconnect

**Disconnect** deletes the login from this computer. It does not revoke it on GitHub. To revoke it, use [GitHub's application settings](https://github.com/settings/applications).

If GitHub refuses the login, Studio removes it, continues signed out and says **GitHub login expired**.

## Turn it on in your own build

1. [Register an OAuth app](https://github.com/settings/applications/new) on GitHub.
2. In the app's settings, enable **Device Flow**. No client secret is needed.
3. Start Studio with the app's client ID:

```sh
FINTHESIS_GITHUB_CLIENT_ID=your-client-id ft studio
```

To build it in, set `CLIENT_ID` in `forge/lab/discovery/login.py`.
