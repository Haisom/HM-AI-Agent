# Phase 8 · Paired desktop companion

The PC can answer a paired client's status request and ask that client to
display a short message. The client opens the connection in both cases.
A reply identifies the request it answers. A receipt tells the PC that
the companion stored the message. It does not prove a person read it.

This first client runs in a terminal. It works without internet, a model,
a cloud account or a background service. Chat, Windows controls, memory,
MCP and AI collaboration cannot issue companion commands. Keep llama.cpp
on loopback. Never forward the gateway port.

## Try both roles on one PC

Use a normal PowerShell window in a trusted, writable checkout. You need
Python 3.10+ with [TLS 1.3 support](https://docs.python.org/3/library/ssl.html)
and a trusted [OpenSSL 3 executable](https://docs.openssl.org/3.5/man1/openssl-req/)
on PATH for offline certificate creation. No package download occurs.

```powershell
openssl version
python -S -B -m scripts.check_companion
```

The drill creates two temporary identities inside `.local`, starts a
separate gateway process on a random loopback port and tests status,
delivery, a second poll, the receipt and live revocation. It stops its
gateway and removes its test identities. Automated tests also cover a
lost receipt, expired messages, incorrect certificates, simultaneous
duplicates and replay after restart.

## Pair two profiles

For a manual loopback demo, run both commands in the same checkout.
For two PCs, run only `init desktop` on the first and only `init tablet`
on the second. The names are examples. Use short lowercase names. A
profile is tied to this installation and its Windows account. The
project selected with `--root` does not determine the device identity.

```powershell
python main.py --lan init desktop
python main.py --lan init tablet
```

Each command prints a **public certificate path** and a SHA-256
fingerprint. Use `python main.py --lan identity desktop` to display
them again. On separate machines transfer only the other device's
`device.crt` to a local file, for example on trusted removable media.
Replace the certificate paths below with those local copies.

Read each 64-character fingerprint directly from the other device or
confirm it through an independent trusted channel. A matching value
supplied beside an untrusted download would prove nothing. **Never
copy `device.key` or the database to the other device.**

On the desktop grant the tablet permission to read the desktop's status.

```powershell
$tabletFingerprint = Read-Host "SHA-256 shown on the tablet"
python main.py --lan pair desktop tablet .\.local\lan\tablet\device.crt $tabletFingerprint --allow status
python main.py --lan peers desktop
```

On the companion allow the desktop to send it display messages.

```powershell
$desktopFingerprint = Read-Host "SHA-256 shown on the desktop"
python main.py --lan pair tablet desktop .\.local\lan\desktop\device.crt $desktopFingerprint --allow display
```

Permissions are local to each profile. Pairing permits transport for
the peer's own queue and receipts. Status access and acceptance of
display messages require the respective local grants. There is no
remote shell, file browser, prompt forwarding or approval of PC actions.

## Exchange a status and a display message

Start the gateway in its own desktop terminal. The default host is
`127.0.0.1`, port `49312` and lifetime 600 seconds. Stop it early with
Ctrl+C. Only `serve` opens a companion listener.

```powershell
python main.py --lan serve desktop
```

In a second desktop terminal, publish a short update specifically for
this peer and queue a message. Each defaults to 120 seconds. Choose
`--ttl 1` through `--ttl 300` to change this.

```powershell
python main.py --lan publish desktop tablet "Build 42 passed"
python main.py --lan send desktop tablet "Review is ready"
```

On the companion, check status and poll for one message.

```powershell
python main.py --lan status tablet desktop 127.0.0.1
python main.py --lan sync tablet desktop 127.0.0.1
python main.py --lan inbox tablet
```

The response contains gateway readiness, protocol version and any
unexpired update for this peer. Readiness says nothing about a model
or build. The next command should print `[desktop] Review is ready`.
A second sync should return `empty`. Use `--watch 60` with `sync` for
one minute of polling every two seconds. It stops on connection errors.
Run it again after reconnecting.

On the desktop check for `acknowledged`. To cancel a message that is
still `queued` use `python main.py --lan cancel desktop REQUEST_ID`
with the ID printed by `send`. A sent message may already be visible.

```powershell
python main.py --lan outbox desktop
python main.py --lan revoke desktop tablet
```

Revocation immediately blocks new actions on that profile, including
on a previously authenticated connection. It clears pending messages
and updates for the peer. A repeat status check should fail. To end trust
at both ends, also run `python main.py --lan revoke tablet desktop` on
the companion. Retired aliases and fingerprints stay blocked. To pair
again after mutual revocation, create fresh profiles on both ends.

## Private LAN use and limits

For two machines on a trusted private LAN, explicitly bind the desktop
to its own private IPv4 address with `serve desktop --bind 192.168.1.20`
and substitute the actual address for `127.0.0.1` in both client commands.
Use matching `--port` values if changing ports. Only numeric loopback and
RFC 1918 IPv4 addresses are accepted. Check local firewall policy and
device clocks. hAIsom does not change firewall rules, perform discovery,
start at login or provide internet routing.

- Both endpoints require TLS 1.3 and the exact locally paired certificate.
  Setup creates a one-year self-signed certificate. Replace an expiring
  or compromised profile with a fresh identity. Protect the unencrypted
  keys and SQLite state under `.local/lan` with Windows account permissions
  and disk encryption. See the [security policy](../SECURITY.md).
- Use short, non-sensitive text. Each line is limited to 160 printable
  characters. The gateway accepts four concurrent connections, 16 active
  pairings and 32 pending displays per peer. A frame is at most 4 KiB.
- Requests include both device identities, an action, arguments, a random
  ID and a validity window. Keep clocks within five seconds of each other.
  Replay records survive restart until expiry. If a receipt is lost,
  another sync can acknowledge the same inbox entry without displaying it
  twice. If interrupted after storage, check `inbox` before expiry.
- Expired text is removed on the next successful profile transaction.
  Acknowledgment clears the queued body. Delivery metadata can remain for
  a day after expiry. Terminal history and backups can retain copies.
- Verification used two processes and real TLS on one Windows PC.
  Physical LAN, phone and Wii clients still need separate hardware checks.
  The [roadmap](agent-roadmap.md) covers future device integrations.
