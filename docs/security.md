# Security

What `nokori` does with your credentials, where it connects, and which certificates it trusts.

## Credentials

- nokori uses the vendors' own stored logins and the environment variable you name for an admin key. It has no login flow and never writes, copies or refreshes a credential.
- Tokens and the admin key exist only in memory and in one HTTP header; they are never on a command line, in output, in `--debug`, in an error or in the cache.
- The configured admin key variable is removed from the environment of every program nokori starts.
- A Console Admin key belongs to the organization and can reach write-capable APIs. nokori only ever sends GET with it, but the key in your environment is powerful: any other program you start can read it there.
- Vendor tools may rewrite their own stored login when asked for status or quota; that is their behavior, not nokori's.

## Output

No text of a vendor's answer or error reaches the output: failures are shown as reason codes with nokori's own messages, and labels from a vendor appear only when they are short plain tokens.

## Network

nokori's own HTTP is GET only, to `api.anthropic.com` only, with certificate verification, no redirects, a 1 MiB bound and a 10-second deadline for connecting, the TLS handshake and the answer. Proxy settings from the environment are not used.

`codex`, `gh` and `claude` make their own connections, with their own settings. What nokori asks of them is in [providers](providers.md).

## Certificates

Trusted certificates come from the first of these that applies:

1. the file that `SSL_CERT_FILE` names, when it is set and not empty;
2. the file that `NOKORI_CA_BUNDLE` names, when it is set and not empty;
3. the system bundle.

The Nix package and the release archives set `NOKORI_CA_BUNDLE` to the certificates they bring, unless you set it. The release archives do this also when it is set but empty. A variable that names no usable certificates fails closed (`tls_trust_unavailable`): nokori does not go on to the next one. `SSL_CERT_DIR` is not read.

The certificates of an installed version do not change. To trust another list, for example your system's or a newer one, name it in `SSL_CERT_FILE`.
