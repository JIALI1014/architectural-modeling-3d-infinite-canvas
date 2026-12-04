# Security

The service is intended for one user on the local machine. It binds only to
127.0.0.1 and authenticates API access with a per-session secret. Do not expose
it through a public tunnel or reuse the token in another service.

The connector JSON grants local access to that session. Keep it outside the
repository. Do not paste it, a private session URL, project screenshots or
native document paths in public issues. Native capture reports are not remote
attestation: another local client with the secret may submit a capture report.

The program does not call an image provider automatically. A current AI client
may send the selected image to its configured provider only as part of an
explicit user request and that client's actual tools and data policy.

Use GitHub's private vulnerability report entry if it is enabled for this
repository. Until a private channel is available, open only a nonsensitive
request for a disclosure contact; do not post exploit details or secrets.
This project makes no guaranteed response-time or commercial support promise.

If credentials have been exposed, close the session and create a fresh one.
Removing a committed file does not revoke credentials or erase copies.
