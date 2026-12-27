# Security

What `nokori` does with your credentials, where it connects, and which certificates it trusts.

## Credentials

- nokori uses the vendors' own stored logins and the environment variables you name for Claude admin billing and OpenRouter. It has no login flow and never writes, copies or refreshes a credential.
- Tokens and keys go only in the appropriate HTTP header for their provider. They are never on a command line, in output, in `--debug`, in an error or in the cache.
- nokori removes both configured key variables from every child environment, even when the provider is off. Keep secrets in dedicated variables. Other programs you start can read them, and nokori cannot identify copies under other names.
- For OpenRouter choose only Billing Read Only on the intended account. Broader management keys can change account settings or buy credits. See [OpenRouter](providers.md#openrouter).
- A Console Admin key belongs to the organization and can reach write-capable APIs. nokori only ever sends GET with it, but the key in your environment is powerful: any other program you start can read it there.
- Vendor tools may rewrite their own stored login when asked for status or quota; that is their behavior, not nokori's.

## Output

No text of a vendor's answer or error reaches the output: failures are shown as reason codes with nokori's own messages, and labels from a vendor appear only when they are short plain tokens.

## Network

nokori sends GET requests to `api.anthropic.com` for Claude and to `openrouter.ai/api/v1/credits` for OpenRouter. Each client checks the request path and credential type. Both verify the certificate chain and hostname, refuse redirects, limit responses to 1 MiB and allow 10 seconds for connection, TLS handshake and response. Proxy settings from the environment are not used.

`codex`, `gh` and `claude` make their own connections, with their own settings. [Providers](providers.md) says what nokori asks them for.

## Certificates

Trusted certificates come from the first of these that applies:

1. the file that `SSL_CERT_FILE` names, when it is set and not empty;
2. the file that `NOKORI_CA_BUNDLE` names, when it is set and not empty;
3. the system bundle.

The Nix package and the release archives set `NOKORI_CA_BUNDLE` to the certificates they bring, unless you set it. The release archives also do so when it is set but empty. A variable that names no usable certificates fails closed (`tls_trust_unavailable`): nokori does not go on to the next one. `SSL_CERT_DIR` is not read.

The certificates of an installed version do not change. To trust another list, for example your system's or a newer one, name it in `SSL_CERT_FILE`.
