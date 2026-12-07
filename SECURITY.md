# Security

omamove copies a description of one computer to another and then installs
software and writes files there. This page says what protects that, and what
does not.

## What is being protected

1. **The setup in transit.** It contains your `.bashrc`, keybindings and app
   list. Nobody else on the network should read or change it.
2. **The new computer.** A setup decides which packages are installed (AUR
   packages run build scripts) and what goes in `.bashrc`. Whoever supplies a
   setup can run code as you on the receiving computer. So only the computer
   you are holding the code for may supply one.

## Pairing

- `omamove receive` creates a certificate and key that exist only for that
  pairing, in a private temporary folder, and deletes them afterwards.
- The code it shows is 16 characters from a 32-character alphabet:
  - **12 characters (60 bits)** are the start of the SHA-256 of the
    certificate's public key. The sender completes a TLS 1.3 handshake and
    refuses to continue unless the key that signed the handshake matches.
    Certificate validation by a CA is off on purpose; this check replaces it.
    To pose as the new computer an attacker must produce a key matching those
    60 bits within the 15 minutes the code is valid.
  - **4 characters (20 bits)** are a random secret. The sender gives it inside
    the TLS connection. The receiver compares it in constant time, accepts
    nothing without it, and ends the pairing after three wrong tries, so
    guessing succeeds with a chance of about 3 in a million.
- The listener is bound only while the code is on screen, accepts one setup of
  at most 512 MiB, and closes. On Omarchy the firewall blocks incoming
  connections, so `receive` adds one `ufw` rule for TCP port 47800 and deletes
  it when pairing ends. If the process is killed the rule can be left behind:
  `sudo ufw delete allow 47800/tcp` removes it.
- Finding the new computer means trying to connect to that port on the
  addresses of your own local network and, if you use Tailscale, of your own
  online Tailscale computers. Nothing is broadcast and no server
  outside your network is contacted.

## What a received setup can and cannot do

Every entry is checked before it is shown, and entries that fail are dropped
with a warning:

- **Files** must be plain paths under your home folder, never under `~/.ssh`,
  keyrings, browser profiles or other credential locations, never a symlink
  target outside home, and the stored copy must match its recorded hash.
- **Packages** must be plain package names; they go to `pacman` or `yay` after
  `--`.
- **Plugins** are installed only through `omarchy plugin add`, without
  `--yes`, so Omarchy's own third-party warning appears for each one.
- **Themes** from git are cloned into `~/.config/omarchy/themes` under a
  checked name, after Omarchy's own address check. They are not switched to.
- **Default apps and login shell** must be one of the fixed choices Omarchy
  offers; the shell must already be listed in `/etc/shells`.
- **Bar layout** may only name widgets; each computer keeps its own
  token-like widget settings.
- **Browser extensions** are the one thing written outside your home folder,
  using each browser's own way to pre-install from its store:
  - Chromium, Chrome, Brave, Brave Origin and Edge: a one-line file named
    after the extension's 32-letter id in that browser's extensions folder
    (for example `/usr/lib/chromium/extensions`), pointing at the Chrome Web
    Store or Edge Add-ons. No other address is ever written.
  - Firefox and Zen: an `ExtensionSettings` entry per add-on in
    `/etc/firefox/policies/policies.json` or `/etc/zen/policies/policies.json`,
    pointing at addons.mozilla.org. Policies already in force are kept: when
    the system file does not exist yet, it is started from the one shipped
    beside the browser. A policy file that cannot be parsed is left alone.

  A setup can therefore make your browser install any extension from its
  official store; the names are shown before you choose Apply. Only ids and
  names are read from the sending browser's profile.
- Nothing under `/etc`, no services, no sudoers changes, no shell commands.

That limits a setup to what you could do in your own home folder and with
your package manager. It does not make an untrusted setup safe: an app list
and a `.bashrc` are code. Only receive from a computer you trust.

## What never leaves the sending computer

Credential folders (`~/.ssh`, `~/.gnupg`, keyrings, cloud CLIs, browser
profiles), files whose names look like keys or tokens, any file whose content
looks like a private key or access token, and token-like keys in the bar
settings. These checks are heuristics; look at what `omamove send` lists
before sending if a config file of yours holds a secret.

## Reporting a problem

Open an issue at https://github.com/elwoodradley/omarchy-omamove/issues, or
for anything sensitive use GitHub's private vulnerability reporting on that
repository.
