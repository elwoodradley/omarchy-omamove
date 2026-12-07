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
  at most 512 MiB, and closes. The setup is unpacked as a stream with a budget
  of 20,000 entries and 1 GiB expanded; passing either stops the unpacking and
  removes what was extracted.
- On Omarchy the firewall blocks incoming connections, so `receive` adds one
  `ufw` rule for TCP port 47800, marked with the comment `omamove pairing`,
  and deletes it when pairing ends, including on Ctrl+C, a closed window or a
  kill. Afterwards it reads the rules back and warns if they are not exactly
  what they were. If you already have your own rule for that port, omamove
  adds nothing and removes nothing. A rule left by a pairing that was killed
  outright (`kill -9`, power loss) is recognised by its comment and removed
  by the next pairing; `sudo ufw delete allow 47800/tcp comment 'omamove pairing'` removes it by hand.
- Finding the new computer means trying to connect to that port on the
  addresses of your own local network and, if you use Tailscale, of your own
  online Tailscale computers. Nothing is broadcast and no server
  outside your network is contacted.

## What a received setup can and cannot do

Every entry is checked before it is shown, and entries that fail are dropped
with a warning:

- **Files** must be plain paths under your home folder. They are refused if
  they are, or lead through a linked folder into, a credential location
  (`~/.ssh`, keyrings, browser profiles and the like) or a place that runs
  code by itself or that Omarchy manages: `~/.config/omarchy/shell.json`,
  Omarchy plugins and hooks, autostart, systemd user units, `environment.d`,
  `~/.local/bin`, app launchers, and browser flag files. The stored copy must
  match its recorded hash, and no file arrives writable by others or setuid.
  Any file outside the usual config set is listed by name before you choose
  Apply, as is every git address a plugin or theme is fetched from.
- **Packages** must be plain package names; they go to `pacman` or `yay` after
  `--`.
- **Plugins** are installed only through `omarchy plugin add`, without
  `--yes`, so Omarchy's own third-party warning appears for each one.
- **Themes** from git are cloned into `~/.config/omarchy/themes` under a
  checked name, after Omarchy's own address check. They are not switched to.
- **Default apps and login shell** must be one of the fixed choices Omarchy
  offers; the shell must already be listed in `/etc/shells`.
- **Bar layout** names widgets and where they sit. Omarchy's own widgets also
  bring their plain settings (a clock format, a city list), with every
  setting the bar could turn into a command, a script or a click action
  removed. Any other widget is only named, and keeps the settings it has on
  the receiving computer, including its tokens.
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

  These files are written with `sudo /usr/bin/install`; nothing from the
  plugin or the setup runs as root. What each file held before is saved, and
  `omamove undo` puts it back byte for byte, or removes the file if it was not
  there. A file that has been edited since the move is left alone and named.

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

## A setup carried as a file

`omamove send --file` writes the setup to a file that is neither encrypted nor
signed. Anyone who can read it sees your config and app list, and anyone who
can change it before `omamove receive --file` decides what is installed on the
new computer. Carry it yourself, and do not receive a file you did not make.

## Looking closer

`omamove review FILE`, and "Look closer first" before Apply, print everything a
setup would do and point at config lines that fetch or run something. They also
prepare a folder and a prompt for a coding agent, and can open your default
agent on it. Files written by a stranger can contain instructions aimed at an
agent, so omamove never uses Omarchy's agent shortcut, which runs agents
without permission prompts. Claude Code is started in plan mode with only its
read and web tools; Codex in its read-only sandbox; any other agent plainly,
never with a switch that lets it act unasked. The review folder holds copies
to read, with no execute permission.

## What these checks do not promise

A setup you accept can still run code as you: that is what installing apps and
replacing `.bashrc` or Hyprland config means. The checks above keep a setup to
the places and names shown on the review screen; they do not make a stranger's
setup safe. The secret detection on the sending side looks for well-known
token formats, `NAME_TOKEN=value` style lines and passwords inside addresses.
It cannot recognise every secret, so read what `omamove send` lists if one of
your config files holds something private.

This design was reviewed once by an independent automated pass, which found
and led to fixes for a bar-layout command injection, a write through a linked
folder, unrestricted config destinations, and ways to stall pairing. That
review did not finish, so treat it as partial.

## Reporting a problem

Open an issue at https://github.com/elwoodradley/omarchy-omamove/issues, or
for anything sensitive use GitHub's private vulnerability reporting on that
repository.
